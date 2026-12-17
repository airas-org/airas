import httpx

from airas.infra.github_client import GithubClient


def test_the_activity_of_a_ref_is_read_to_the_last_page() -> None:
    asked: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        asked.append(str(request.url))
        if "after=" in str(request.url):
            return httpx.Response(200, json=[{"id": 2}])
        following = "https://api.github.com/repos/o/r/activity?after=x"
        return httpx.Response(
            200, json=[{"id": 1}], headers={"Link": f'<{following}>; rel="next"'}
        )

    client = GithubClient(
        github_token="test-token",
        sync_session=httpx.Client(transport=httpx.MockTransport(handler)),
    )
    assert client.list_repository_activity("o", "r", "main") == [{"id": 1}, {"id": 2}]
    assert asked == [
        "https://api.github.com/repos/o/r/activity?ref=main&per_page=100",
        "https://api.github.com/repos/o/r/activity?after=x",
    ]
