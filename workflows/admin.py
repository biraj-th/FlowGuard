"""
Admin site for workflows (Week 3 "done when": the admin can define a
leave-approval workflow).

How an admin defines a workflow here:
  1. Workflows > Add: enter the name and the states (exactly one initial),
     then "Save and continue editing".
  2. The Transitions section now appears, with state drop-downs limited to
     THIS workflow's states. Add transitions, tick allowed roles, save.
  3. "Definition problems" at the top lists anything that would make the
     workflow unusable (unreachable state, dead end, ...). Empty = usable.

Requests are read-only here. A request's state must only change through the
transition engine (Week 4). An editable current_state field in the admin
would be a back door around every permission rule.

Week 4: once any request uses a workflow, its states and transitions become
read-only here (and are guarded by signals.py everywhere else). The
"Copy as new workflow" action makes an editable copy.
"""

from django import forms
from django.contrib import admin
from django.db.models import Count
from django.utils.html import format_html_join

from .models import Request, RequestHistory, State, Transition, Workflow
from .services import (
    copy_workflow,
    workflow_is_locked,
    workflow_problems,
)


class LockAwareInline(admin.TabularInline):
    """Read-only once the parent workflow has requests (Week 4 lock)."""

    def _editable(self, workflow) -> bool:
        if workflow is None:
            return True
        # Cache on the workflow OBJECT (built fresh per HTTP request), never on
        # `self`: one ModelAdmin instance serves every request in the process.
        if not hasattr(workflow, "_locked"):
            workflow._locked = workflow_is_locked(workflow.pk)
        return not workflow._locked

    def has_add_permission(self, request, obj=None):
        return self._editable(obj) and super().has_add_permission(request, obj)

    def has_change_permission(self, request, obj=None):
        return self._editable(obj) and super().has_change_permission(request, obj)

    def has_delete_permission(self, request, obj=None):
        return self._editable(obj) and super().has_delete_permission(request, obj)


class StateInlineFormSet(forms.BaseInlineFormSet):
    def clean(self):
        super().clean()
        live = [
            f for f in self.forms
            if f.cleaned_data and not f.cleaned_data.get("DELETE", False)
        ]
        initial = [f for f in live if f.cleaned_data.get("is_initial")]
        # The partial unique index would also catch two initial states, but
        # only as an IntegrityError (a 500 page) when the second row is saved.
        # Checking the whole formset here turns it into a normal form error.
        if live and len(initial) != 1:
            raise forms.ValidationError(
                f"Exactly one state must be marked initial (found {len(initial)})."
            )


class StateInline(LockAwareInline):
    model = State
    formset = StateInlineFormSet
    fields = ("name", "is_initial", "is_final")
    extra = 0

    def get_extra(self, request, obj=None, **kwargs):
        return 4 if obj is None else 0


class TransitionInline(LockAwareInline):
    model = Transition
    fields = ("name", "from_state", "to_state", "allowed_roles", "condition")
    extra = 1

    def get_formset(self, request, obj=None, **kwargs):
        formset = super().get_formset(request, obj, **kwargs)
        # get_formset builds a NEW form class on every call, so changing
        # base_fields here is per-request and safe. (Storing `obj` on `self`
        # instead would leak between concurrent requests: ModelAdmin objects
        # are shared by every request in the process.)
        states = State.objects.filter(workflow=obj) if obj else State.objects.none()
        form = formset.form
        form.base_fields["from_state"].queryset = states
        form.base_fields["to_state"].queryset = states
        roles_field = form.base_fields["allowed_roles"]
        roles_field.required = True
        roles_field.widget = forms.CheckboxSelectMultiple(choices=roles_field.choices)
        return formset


@admin.register(Workflow)
class WorkflowAdmin(admin.ModelAdmin):
    # No "usable" column here: computing workflow_problems() per row cost
    # 5 queries per workflow (see week03_bugs.md). It is shown on the change page.
    list_display = ("name", "is_active", "state_count", "transition_count", "created_at")
    list_filter = ("is_active",)
    search_fields = ("name",)
    readonly_fields = ("lock_status", "definition_problems")
    actions = ["copy_as_new_workflow"]

    def get_fields(self, request, obj=None):
        base = ["name", "description", "is_active"]
        return base + ["lock_status", "definition_problems"] if obj else base

    @admin.display(description="Lock status")
    def lock_status(self, obj):
        count = obj.requests.count()
        if not count:
            return "Editable: no requests use this workflow yet."
        return (
            f"Locked: {count} request(s) use this workflow, so its states and transitions "
            "cannot change. Use the 'Copy as new workflow' action to make an editable copy."
        )

    @admin.action(description="Copy as new workflow (inactive, editable)")
    def copy_as_new_workflow(self, request, queryset):
        for workflow in queryset:
            copy = copy_workflow(workflow, actor=request.user)
            self.message_user(request, f"Copied {workflow.name!r} as {copy.name!r} (inactive).")

    def get_inline_instances(self, request, obj=None):
        # Transitions need existing states to point at, so they only appear
        # once the workflow and its states have been saved.
        inlines = [StateInline(self.model, self.admin_site)]
        if obj is not None:
            inlines.append(TransitionInline(self.model, self.admin_site))
        return inlines

    def get_queryset(self, request):
        return (
            super()
            .get_queryset(request)
            .annotate(
                _states=Count("states", distinct=True),
                _transitions=Count("transitions", distinct=True),
            )
        )

    @admin.display(description="States", ordering="_states")
    def state_count(self, obj):
        return obj._states

    @admin.display(description="Transitions", ordering="_transitions")
    def transition_count(self, obj):
        return obj._transitions

    @admin.display(description="Definition problems")
    def definition_problems(self, obj):
        problems = workflow_problems(obj)
        if not problems:
            return "None. This workflow is usable."
        return format_html_join("\n", "<div>&bull; {}</div>", ((p,) for p in problems))


class RequestHistoryInline(admin.TabularInline):
    """Read-only: only the transition engine writes history (Week 5)."""

    model = RequestHistory
    fields = readonly_fields = ("timestamp", "transition", "actor", "from_state", "to_state", "comment")

    def has_add_permission(self, request, obj=None):
        return False

    has_change_permission = has_delete_permission = has_add_permission


@admin.register(Request)
class RequestAdmin(admin.ModelAdmin):
    list_display = ("id", "title", "workflow", "current_state", "created_by", "amount", "created_at")
    list_filter = ("workflow", "current_state")
    search_fields = ("title", "created_by__username")
    list_select_related = ("workflow", "current_state", "created_by")
    readonly_fields = (
        "workflow", "current_state", "created_by", "title", "data", "amount",
        "created_at", "updated_at",
    )
    inlines = [RequestHistoryInline]

    def has_add_permission(self, request):
        return False  # requests are created through the service/API only

    def has_delete_permission(self, request, obj=None):
        return False  # history must survive; Week 6's audit log depends on it
