from foo_coworkers.contracts import Source
from foo_coworkers.coworkers import templates
from foo_coworkers.coworkers.form import (
    TEXTS,
    Submission,
    all_templates,
    form_template,
    picks,
    problems,
    signed_state,
)
from foo_coworkers.db import Sessions
from foo_coworkers.models import FormTemplate
from foo_coworkers.settings import get_settings

SETTINGS = get_settings()
BASES = {"policy-helper", "it-helpdesk", "who-owns"}
VISIBLE: dict[Source, set[str]] = {
    "bookstack": {"company-policies", "finance"},
    "redmine": {"finance", "it"},
    "mattermost": {"help-it", "ask-finance"},
    "gitea": set(),
}


def submission(**changes: object) -> Submission:
    values = {
        "base": "policy-helper",
        "name": "expense-helper",
        "display_name": "Expense Helper",
        "spaces": ["finance"],
        "projects": ["finance"],
        "channels": None,
        "scope_channels": "ask-finance",  # a single pick may come as one value
        **changes,
    }
    return Submission.parse(values)


def check(form: Submission, name_taken: bool = False) -> dict[str, str]:
    return problems(
        form,
        bases=BASES,
        visible=VISIBLE,
        name_taken=name_taken,
        denylist=SETTINGS.denylist,
        limits=SETTINGS.form,
    )


def test_a_valid_form_has_no_problems() -> None:
    form = submission()
    assert (form.channels, form.scope_channels) == ((), ("ask-finance",))
    assert check(form) == {}


def test_name_must_be_a_valid_free_username() -> None:
    for bad in ("X", "1abc", "has space", "a" * 23):
        assert "name" in check(submission(name=bad))
    assert check(submission(), name_taken=True)["name"] == TEXTS.errors["name_taken"].format(
        name="expense-helper"
    )


def test_display_name_and_base_are_required() -> None:
    errors = check(submission(display_name="  ", base="runbook-flagger"))
    assert set(errors) == {"display_name", "base"}


def test_restricted_or_invisible_picks_are_refused() -> None:
    errors = check(
        submission(
            spaces=["people-ops-confidential", "finance"],  # restricted (D-05)
            projects=["eng"],  # not visible to this requester
            channels=["payroll"],  # restricted
            scope_channels=["help-it"],
        )
    )
    assert set(errors) == {"spaces", "projects", "channels"}
    assert "people-ops-confidential" in errors["spaces"] and "finance" not in errors["spaces"]


def test_picks_reads_lists_single_values_and_nothing() -> None:
    assert (picks(None), picks(""), picks("a"), picks(["a", "b"])) == ((), (), ("a",), ("a", "b"))


def test_state_is_per_user() -> None:
    assert signed_state("u1", "secret") != signed_state("u2", "secret")
    assert signed_state("u1", "secret") != signed_state("u1", "other")


def row(**changes: object) -> FormTemplate:
    values = {
        "name": "expense-helper",
        "base": "policy-helper",
        "display_name": "Expense Helper",
        "owner": "lee.kowalski",
        "channels": [],
        "spaces": ["finance"],
        "projects": [],
        "scope_channels": [],
        **changes,
    }
    return FormTemplate(**values)


def test_form_template_keeps_the_base_and_takes_the_picks() -> None:
    base = templates.load(SETTINGS.coworkers.templates_dir / "policy-helper.yaml")
    made = form_template(row(), base, SETTINGS.denylist)
    assert (made.name, made.owner, made.instructions, made.tools) == (
        "expense-helper",
        "lee.kowalski",
        base.instructions,
        base.tools,
    )
    assert made.scope.sources == base.scope.sources
    assert (made.scope.spaces, made.scope.projects) == (frozenset({"finance"}), frozenset())
    assert made.channels.access == "block"  # no channels picked: DMs and every unrestricted channel
    assert set(made.channels.names) == set(SETTINGS.denylist.channels)
    assert form_template(row(channels=["ask-finance"]), base, SETTINGS.denylist).channels.access == "allow"


async def test_all_templates_adds_the_form_made_ones(sessions: Sessions) -> None:
    async with sessions() as session, session.begin():
        session.add(row())
    names = [template.name for template in await all_templates(SETTINGS, sessions)]
    assert names[-1] == "expense-helper"
    assert set(names[:-1]) == {path.stem for path in SETTINGS.coworkers.templates_dir.glob("*.yaml")}
