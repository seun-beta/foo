from foo_coworkers.contracts import Source
from foo_coworkers.coworkers import templates, texts
from foo_coworkers.coworkers.form import (
    Submission,
    all_templates,
    dialog,
    form_template,
    offered,
    problems,
    signed_state,
)
from foo_coworkers.db import Sessions
from foo_coworkers.models import FormTemplate
from foo_coworkers.settings import get_settings

SETTINGS = get_settings()
BASES = {
    name: templates.load(SETTINGS.coworkers.templates_dir / f"{name}.yaml")
    for name in ("service-desk", "it-helpdesk", "pr-helper", "blank")
}
VISIBLE: dict[Source, set[str]] = {
    "bookstack": {"company-policies", "finance"},
    "redmine": {"finance", "it"},
    "mattermost": {"help-it", "ask-finance"},
    "gitea": {"foo/billing"},
}


def submission(**changes: object) -> Submission:
    values = {
        "base": "service-desk",
        "name": "finance-desk",
        "display_name": "Finance Desk",
        "spaces": ["finance"],
        "projects": ["finance"],
        "channels": None,
        "scope_channels": "ask-finance",  # a single pick may come as one value
        "tickets": True,
        "wiki_edits": "false",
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
    assert form.capabilities == ("tickets",)
    assert check(form) == {}


def test_only_the_writes_a_template_allows_are_offered() -> None:
    assert offered(BASES["service-desk"]) == ["tickets", "wiki_edits"]
    assert offered(BASES["pr-helper"]) == ["pull_requests"]
    errors = check(submission(base="pr-helper", tickets=True))
    assert errors == {"tickets": texts.ERRORS["not_offered"].format(base="pr-helper")}


def test_name_must_be_a_valid_free_username() -> None:
    for bad in ("X", "1abc", "has space", "a" * 23):
        assert "name" in check(submission(name=bad))
    assert check(submission(), name_taken=True)["name"] == texts.ERRORS["name_taken"].format(
        name="finance-desk"
    )


def test_display_name_and_base_are_required() -> None:
    errors = check(submission(display_name="  ", base="assistant"))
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


def test_state_is_per_user() -> None:
    assert signed_state("u1", "secret") != signed_state("u2", "secret")
    assert signed_state("u1", "secret") != signed_state("u1", "other")


def row(**changes: object) -> FormTemplate:
    values = {
        "name": "finance-desk",
        "base": "service-desk",
        "display_name": "Finance Desk",
        "owner": "lee.kowalski",
        "channels": [],
        "spaces": ["finance"],
        "projects": ["finance"],
        "scope_channels": [],
        "repos": [],
        "capabilities": ["tickets"],
        "instructions": "",
        **changes,
    }
    return FormTemplate(**values)


def test_form_template_keeps_the_base_and_takes_the_picks() -> None:
    base = BASES["service-desk"]
    made = form_template(row(), base, SETTINGS.denylist)
    assert (made.name, made.owner, made.instructions, made.base_only) == (
        "finance-desk",
        "lee.kowalski",
        base.instructions,
        False,
    )
    granted = {tool for tools in made.tools.values() for tool in tools}
    assert {"search_knowledge", "create_ticket", "update_ticket"} <= granted  # answers, and tickets ticked
    assert not granted & {"update_page", "create_page"}  # wiki edits not ticked
    assert made.scope.sources == base.scope.sources
    assert (made.scope.spaces, made.scope.projects) == (frozenset({"finance"}), frozenset({"finance"}))
    no_writes = form_template(row(capabilities=[]), base, SETTINGS.denylist)
    assert list(no_writes.tools) == [url for url in base.tools if "knowledge" in url]  # empty servers dropped
    assert made.channels.access == "block"  # no channels picked: DMs and every unrestricted channel
    assert set(made.channels.names) == set(SETTINGS.denylist.channels)
    assert form_template(row(channels=["ask-finance"]), base, SETTINGS.denylist).channels.access == "allow"


async def test_all_templates_adds_the_form_made_ones(sessions: Sessions) -> None:
    async with sessions() as session, session.begin():
        session.add(row())
    names = [template.name for template in await all_templates(SETTINGS, sessions)]
    assert names[-1] == "finance-desk"
    files = {path.stem for path in SETTINGS.coworkers.templates_dir.glob("*.yaml")}
    assert set(names[:-1]) == files - {"service-desk", "team-assistant", "blank"}  # base-only: no bot


def test_every_label_and_help_text_fits_mattermost_dialogs() -> None:
    assert all(len(label) <= texts.LABEL_MAX for label in texts.LABELS.values())
    assert all(len(help_text) <= texts.HELP_MAX for help_text in texts.HELP.values())


OWN = "Answers questions about the checkout service. Files bugs in eng when asked."


def test_blank_needs_instructions_and_offers_every_write() -> None:
    assert (
        check(submission(base="blank", tickets=False))["instructions"]
        == texts.ERRORS["instructions_required"]
    )
    assert check(submission(base="blank", instructions=OWN, pull_requests=True)) == {}
    assert offered(BASES["blank"]) == ["tickets", "wiki_edits", "pull_requests"]
    too_long = "x" * (SETTINGS.form.instructions_max_chars + 1)
    assert "instructions" in check(submission(instructions=too_long))


def test_owner_instructions_follow_the_base_and_blank_routes_by_the_first_sentence() -> None:
    blank = form_template(row(base="blank", instructions=OWN), BASES["blank"], SETTINGS.denylist)
    assert blank.instructions.startswith(BASES["blank"].instructions)  # the shared rules come first
    assert blank.instructions.endswith(OWN)
    assert blank.routing == "Answers questions about the checkout service."
    desk = form_template(row(instructions=OWN), BASES["service-desk"], SETTINGS.denylist)
    assert desk.instructions.startswith(BASES["service-desk"].instructions) and desk.instructions.endswith(
        OWN
    )
    assert desk.routing == BASES["service-desk"].routing
    plain = form_template(row(), BASES["service-desk"], SETTINGS.denylist)
    assert plain.instructions == BASES["service-desk"].instructions


def test_the_form_offers_blank_first_and_an_instructions_box() -> None:
    form = dialog(url="u", state="s", bases=BASES, visible=VISIBLE, limits=SETTINGS.form)
    elements = {element["name"]: element for element in form["elements"]}
    assert elements["base"]["options"][0] == {"text": texts.BLANK_OPTION, "value": "blank"}
    assert [option["value"] for option in elements["base"]["options"][1:]] == sorted(set(BASES) - {"blank"})
    assert elements["instructions"]["type"] == "textarea"
