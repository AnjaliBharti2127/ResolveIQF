"""Minimal GitHub REST client for opening pull requests. It has no merge capability by design (D17)."""
import base64

import httpx

from app.config import Settings


class GitHubError(RuntimeError):
    pass


class GitHub:
    def __init__(self, settings: Settings, transport: httpx.BaseTransport | None = None):
        if not settings.github_token or not settings.github_repo:
            raise GitHubError("GitHub integration is not configured (RESOLVEIQ_GITHUB_TOKEN / GITHUB_REPO)")
        self.repo, self.base = settings.github_repo, settings.github_base_branch
        self.client = httpx.Client(base_url="https://api.github.com", timeout=20, transport=transport, headers={
            "Authorization": f"Bearer {settings.github_token}", "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28", "User-Agent": "resolveiq"})

    def _req(self, method: str, path: str, **kw) -> dict:
        r = self.client.request(method, f"/repos/{self.repo}{path}", **kw)
        if r.status_code >= 400:
            raise GitHubError(f"GitHub {method} {path} → {r.status_code}: {r.text[:300]}")
        return r.json() if r.content else {}

    def open_pull_request(self, *, branch: str, files: dict[str, callable], title: str, body: str, message: str) -> str:
        """files maps repo path -> function(old_text) -> new_text. Returns the PR URL."""
        base_sha = self._req("GET", f"/git/ref/heads/{self.base}")["object"]["sha"]
        self._req("POST", "/git/refs", json={"ref": f"refs/heads/{branch}", "sha": base_sha})
        for path, transform in files.items():
            current = self._req("GET", f"/contents/{path}", params={"ref": branch})
            old = base64.b64decode(current["content"]).decode()
            new = transform(old)
            self._req("PUT", f"/contents/{path}", json={
                "message": message, "branch": branch, "sha": current["sha"],
                "content": base64.b64encode(new.encode()).decode()})
        pr = self._req("POST", "/pulls", json={"title": title, "head": branch, "base": self.base, "body": body})
        return pr["html_url"]
