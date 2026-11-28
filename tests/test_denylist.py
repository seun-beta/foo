import pytest

from foo_coworkers.contracts import Source
from foo_coworkers.settings import get_settings

DENYLIST = get_settings().denylist


@pytest.mark.parametrize(
    ("source", "container"),
    [
        ("mattermost", "payroll"),
        ("mattermost", "hr-cases"),
        ("mattermost", "security-private"),
        ("mattermost", "exec-private"),
        ("mattermost", "team-exec-staff"),
        ("mattermost", "team-fin-payroll"),
        ("mattermost", "team-people-employee-relations"),
        ("bookstack", "people-ops-confidential"),
        ("redmine", "security"),
        ("redmine", "people"),
    ],
)
def test_blocks_restricted(source: Source, container: str) -> None:
    assert DENYLIST.blocks(source, container)


@pytest.mark.parametrize(
    ("source", "container"),
    [
        ("mattermost", "help-it"),
        ("mattermost", "team-eng-security-iam"),
        ("mattermost", "team-people-hrbp"),
        ("bookstack", "engineering-handbook"),
        ("redmine", "it"),
        ("gitea", "foo/checkout"),
    ],
)
def test_allows_the_rest(source: Source, container: str) -> None:
    assert not DENYLIST.blocks(source, container)
