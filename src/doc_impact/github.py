"""Open a pull request with the approved files, through GitHub's REST API."""

import base64
import hashlib
import json

import httpx


class GitHubPublisher:
    """Runs only after approval. The branch name depends on the content: retrying the same approval
    reuses its pull request, and a different approval never mixes with it."""

    def __init__(self, repository: str, token: str, base: str = "main", folder: str = "data", transport=None):
        self.base, self.folder = base, folder
        self.owner = repository.split("/")[0]
        self._http = httpx.Client(
            base_url=f"https://api.github.com/repos/{repository}",
            headers={"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json"},
            timeout=30,
            transport=transport,
        )

    def _request(self, method: str, path: str, allow=(), **kwargs):
        response = self._http.request(method, path, **kwargs)
        if response.status_code not in allow:
            response.raise_for_status()
        return response

    def _check_unchanged(self, name: str, original: str | None, sha: str):
        """Refuse to overwrite an edit that someone merged after the analysis."""
        response = self._request("GET", f"/contents/{self.folder}/{name}", params={"ref": sha}, allow=(404,))
        current = None
        if response.status_code != 404:
            current = base64.b64decode(response.json()["content"]).decode().replace("\r\n", "\n")
        if current != original:
            raise RuntimeError(f"{name} has changed on {self.base} since the analysis. Run fix again.")

    def publish(self, change: str, files: dict[str, str], originals: dict[str, str], summary: str) -> str:
        digest = hashlib.sha256(json.dumps(files, sort_keys=True).encode()).hexdigest()[:8]
        branch = f"doc-impact/{change}-{digest}"
        if self._request("GET", f"/git/ref/heads/{branch}", allow=(404,)).status_code == 404:
            sha = self._request("GET", f"/git/ref/heads/{self.base}").json()["object"]["sha"]
            for name in files:
                self._check_unchanged(name, originals.get(name), sha)
            self._request("POST", "/git/refs", json={"ref": f"refs/heads/{branch}", "sha": sha})
        for name, text in files.items():
            path = f"/contents/{self.folder}/{name}"
            body = {
                "message": f"Update {name} for {change}",
                "content": base64.b64encode(text.encode()).decode(),
                "branch": branch,
            }
            current = self._request("GET", path, params={"ref": branch}, allow=(404,))
            if current.status_code != 404:
                body["sha"] = current.json()["sha"]
            self._request("PUT", path, json=body)
        found = self._request("GET", "/pulls", params={"head": f"{self.owner}:{branch}", "state": "open"}).json()
        if found:
            self._request("PATCH", f"/pulls/{found[0]['number']}", json={"body": summary})
            return found[0]["html_url"]
        pull = {"title": f"Fix answers affected by {change}", "head": branch, "base": self.base, "body": summary}
        return self._request("POST", "/pulls", json=pull).json()["html_url"]
