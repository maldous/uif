"""Read-only verification of a single UIF document merge on GitHub."""
import json
import os
import re
import subprocess


_QUERY = """
query($owner:String!, $repo:String!, $branch:String!, $head:GitObjectID!) {
  repository(owner:$owner, name:$repo) {
    nameWithOwner
    pullRequests(first:2, headRefName:$branch, baseRefName:"develop") {
      totalCount nodes {
        state baseRefName baseRefOid headRefName headRefOid headRepository { nameWithOwner }
        mergeCommit { oid tree { oid } parents(first:2) { totalCount nodes { oid } } }
        files(first:2) { totalCount nodes { path changeType } }
        reviewThreads(first:100) { totalCount nodes { isResolved } }
      }
    }
    object(oid:$head) { ... on Commit {
      oid tree { oid } parents(first:2) { totalCount nodes { oid } }
      statusCheckRollup { state contexts(first:100) { totalCount nodes {
        ... on CheckRun { name status conclusion checkSuite { app { databaseId } } }
        ... on StatusContext { context state }
      } } }
    } }
  }
}
"""
_GUARD = "GitGuardian Security Checks"


def _read(*args):
    allowed = ("PATH", "HOME", "GH_CONFIG_DIR", "GH_TOKEN", "GITHUB_TOKEN", "LC_ALL", "LANG")
    result = subprocess.run(
        ["gh", "api", "--hostname", "github.com", *args],
        env={key: os.environ[key] for key in allowed if key in os.environ},
        check=True, capture_output=True, timeout=30,
    )
    return json.loads(result.stdout)


def _require(condition, reason):
    if not condition:
        raise RuntimeError(reason)


def _nodes(connection):
    nodes = connection["nodes"]
    _require(isinstance(nodes, list) and len(nodes) == connection["totalCount"],
             "incomplete GitHub evidence")
    return nodes


def _checks(rules, rollup):
    required = [r["parameters"] for r in rules if r["type"] == "required_status_checks"]
    _require(len(required) == 1 and required[0]["strict_required_status_checks_policy"] is True
             and required[0]["required_status_checks"] == [
                 {"context": _GUARD, "integration_id": 46505}],
             "unexpected develop check policy")
    _require(rollup["state"] == "SUCCESS", "checks not successful")
    guards = []
    for check in _nodes(rollup["contexts"]):
        if "context" in check:
            _require(check["context"] != _GUARD and check["state"] == "SUCCESS",
                     "failed or ambiguous commit status")
        else:
            _require(check["status"] == "COMPLETED" and check["conclusion"] == "SUCCESS",
                     "check run not successful")
            if check["name"] == _GUARD:
                guards.append(check["checkSuite"]["app"]["databaseId"])
    _require(guards == [46505], "missing or ambiguous trusted check")


def verify(repo, branch, base_sha, head_sha, path):
    """Return the verified merge SHA or raise RuntimeError without changing GitHub."""
    try:
        _require(re.fullmatch(r"[A-Za-z0-9_-]+/[A-Za-z0-9_-][A-Za-z0-9_.-]*", repo)
                 and re.fullmatch(r"[0-9a-f]{40}", base_sha)
                 and re.fullmatch(r"[0-9a-f]{40}", head_sha)
                 and base_sha != head_sha and branch
                 and re.fullmatch(r"(?:[A-Za-z0-9_-]+/)*[A-Za-z0-9_-]+[.]md", path),
                 "invalid destination scope")
        owner, name = repo.split("/")
        response = _read("graphql", "-f", "query=" + _QUERY, "-f", "owner=" + owner,
                         "-f", "repo=" + name, "-f", "branch=" + branch, "-f", "head=" + head_sha)
        _require(not response.get("errors"), "partial GraphQL response")
        source = response["data"]["repository"]
        pr, = _nodes(source["pullRequests"])
        _require(source["nameWithOwner"] == pr["headRepository"]["nameWithOwner"] == repo
                 and pr["state"] == "MERGED" and pr["baseRefName"] == "develop"
                 and pr["headRefName"] == branch and pr["baseRefOid"] == base_sha
                 and pr["headRefOid"] == head_sha, "unexpected pull request")
        _require(_nodes(pr["files"]) == [{"path": path, "changeType": "MODIFIED"}],
                 "unexpected changed files")
        _require(all(t["isResolved"] is True for t in _nodes(pr["reviewThreads"])),
                 "unresolved discussion")
        head, merge = source["object"], pr["mergeCommit"]
        sha = merge["oid"]
        _require(re.fullmatch(r"[0-9a-f]{40}", sha) and sha not in (base_sha, head_sha)
                 and head["oid"] == head_sha and _nodes(head["parents"]) == [{"oid": base_sha}]
                 and _nodes(merge["parents"]) == [{"oid": base_sha}, {"oid": head_sha}]
                 and re.fullmatch(r"[0-9a-f]{40}", head["tree"]["oid"])
                 and merge["tree"]["oid"] == head["tree"]["oid"], "unexpected merge lineage")
        _checks(_read(f"repos/{repo}/rules/branches/develop"), head["statusCheckRollup"])
        comparison = _read(f"repos/{repo}/compare/{sha}...develop?per_page=1")
        _require(comparison["status"] in ("identical", "ahead")
                 and comparison["merge_base_commit"]["sha"] == sha, "merge absent from develop")
        return sha
    except (KeyError, ValueError, TypeError, AttributeError, OSError, subprocess.SubprocessError) as exc:
        raise RuntimeError("incomplete or ambiguous GitHub destination evidence") from exc
