"""Conservative scope and acceptance parsing for the supported source lane."""

import re

from .engine import Hold, require
from .worker import safe_path

_DENIED = re.compile(
    r"\b(?:on hold|hold off|paused?|defer(?:red)?|embargo|blocked until|"
    r"(?:draft|prepare|write|make|propose|outline) (?:a |an |the )?(?:plan|proposal)\b|"
    r"without (?:making (?:any )?(?:changes?|edits?)|modifying|changing|implementing|editing)|"
    r"not (?:yet )?(?:authori[sz]ed|approved|permitted|ready) (?:to|for)|"
    r"(?:implementation|execution|coding|delivery) (?:authority|permission):? (?:none|no|denied|withheld)|"
    r"wait (?:for|until)|pending approval|awaiting (?:approval|permission)|"
    r"(?:do not|don't|must not|never) (?:yet )?(?:start|proceed|implement|execute|"
    r"change|edit|modify|publish|push|merge|commit|ship|write|work on|"
    r"make (?:any )?(?:changes|edits)|take (?:any )?action)|"
    r"(?:no|without) (?:push(?:es|ing)?|pr[s]?|pull requests?|merg(?:e|es|ing)|publication|commits?|publishing)|"
    r"(?:local|offline|draft|proposal|advisory|evaluation)[ -]only|"
    r"no (?:implementation|automation|coding|changes?|edits?|writes?|code changes?|permission|authority)|"
    r"(?:implementation|execution|changes?|edits?|publication) (?:is |are )?(?:not (?:permitted|authori[sz]ed|approved)|forbidden)|"
    r"(?:analysis|planning|plan|triage|discussion|report|research|investigation|review|read)[ -]only|"
    r"only (?:analyse|analyze|investigate|discuss|review|plan|report))\b|"
    r"^(?:should|shall) we (?:update|change|edit|fix|implement|deploy|publish|add|remove)\b|"
    r"^(?:please )?(?:hold|stop|holds?: (?!none\b))\b|\b(?:hold|stop) (?:this|all|work|implementation|delivery|until)\b",
    re.IGNORECASE | re.MULTILINE,
)
_EXTERNAL = re.compile(
    r"\b(?:deploy|install|restart|activate|go live|roll ?out|upgrade|provision|"
    r"upload|announce|post to|publish (?:to|on) (?!github\b)|"
    r"release (?:a |the |this |to |on |v?\d)|running service|live site|website|"
    r"(?:installation|deployment|activation|rollout) (?:on|in|at|of|to|required|target|must)|"
    r"(?:required?|requires|verify|verified|confirm) (?:the )?(?:installation|deployment|activation|rollout)|"
    r"(?:installed|running|deployed) (?:to|at|in|on)|publish (?:a |the )?(?:package|release|site|artifact)|"
    r"(?:and|then|please|also) (?:send|e-?mail|notify|message|post)|"
    r"send (?:a |an |the )?(?:e-?mail|message|report|notification)|"
    r"(?:via|by|over|to|through|on|in|into) (?:e-?mail|slack|teams|discord|telegram)|"
    r"notify (?:the |our )?(?:team|owner|customer|users?|me)|"
    r"e-?mail (?:the|a|an|this|it|me|us|our|to|results?|summary|report))\b|"
    r"\S+@\S+\.\w+|^(?:please )?e-?mail\b|"
    r"^(?:deployment|delivery|publication)? ?destination:\s*(?!github\b|source\b|repository\b|develop\b)\S",
    re.IGNORECASE | re.MULTILINE,
)


# Keep acceptance and edit scope orthogonal. A delivery restriction must never
# disappear when a scoped prohibition on editing other files is interpreted.
_OTHER_FILES = re.compile(
    r"\b(?:"
    r"(?:do not|don't|must not|never|without) (?:edit\w*|modif\w*|chang\w*|touch\w*) "
    r"(?:any )?(?:other files|other paths|anything else)|"
    r"(?:make )?no (?:other (?:changes|edits)|(?:changes|edits) (?:to|outside) "
    r"(?:any )?(?:other files|other paths|anything else))"
    r")\b",
    re.IGNORECASE,
)
_NEGATIVE_EXTERNAL = re.compile(
    r"no (?:installation|deployment|activation|rollout) "
    r"(?:(?:is|will be) )?(?:required|needed|necessary|requested)",
    re.IGNORECASE,
)
_NEGATIVE_DEPLOYMENT = re.compile(
    r"(?:do not|don['’]t|must not|never) deploy"
    r"(?: (?:it|this|the changes?))?(?: to (?:production|staging))?",
    re.IGNORECASE,
)
_REFERENCE = re.compile(
    r"\b(?:as (?:an? )?(?:example|reference|guide|context|details)|for (?:reference|context|details)|"
    r"reference(?:d)? (?:only|files?)|read[ -]only|refer to|consult|based on|"
    r"(?:see|leave|read|exclude|ignore|consult|compare|preserve|keep)(?=\s)|unchanged|unmodified|untouched|"
    r"except|excluding|but not|other than|"
    r"(?:do not|don\x27t|must not|never|without) (?:edit\w*|modif\w*|chang\w*|touch\w*))\b",
    re.IGNORECASE,
)
_AUTHORITY = re.compile(
    r"\b(?:approv\w*|confirm\w*|authori[sz]\w*|consent|permission|sign[ -]?off|"
    r"go[ -]?ahead|green light|(?:human|manual|legal|owner|external) review)\b",
    re.IGNORECASE,
)
_REVIEW_GATE = re.compile(
    r"\b(?:let me|allow me to) (?:review|see|look at) (?:the )?"
    r"(?:diff|changes?|pull request|pr) before "
    r"(?:it lands|(?:you )?(?:land|merge|publish|push))\b",
    re.IGNORECASE,
)
_CONDITION = re.compile(
    r"\b(?:once|after|when|until|unless|if|pending|subject to|before|await\w*|"
    r"requir\w*|mandator\w*|must|only)\b",
    re.IGNORECASE,
)
_EXCLUSIVE_CONDITION = re.compile(
    r"\bonly (?:(?:proceed|start|continue|merge|publish|implement|deliver) )?"
    r"(?:after|before|if|once|when|unless|subject to)\b",
    re.IGNORECASE,
)
_ROUTINE_CHECK = re.compile(
    r"(?:after|if|once|when) (?:the )?(?:trusted |required |all )?"
    r"(?:ci|checks?|tests?) (?:pass(?:es)?|succeeds?|(?:is|are) green)\s*$",
    re.IGNORECASE,
)
_DELIVERY_RESTRICTION = re.compile(
    r"\b(?:"
    r"(?:do not|don't|must not|never) auto[ -]?merge|"
    r"(?:do not|don't|must not|never) (?:open|create|submit|raise|file) "
    r"(?:(?:a|an|the|any) )?(?:draft )?(?:pr|pull request)s?|"
    r"(?:no|without) (?:remote (?:changes|writes|effects)|merg\w*)|"
    r"(?:branch|pr|pull request|commit|patch)[ -]only|draft (?:pr|pull request)"
    r")\b",
    re.IGNORECASE,
)
_EXTERNAL_REQUIREMENT = re.compile(
    r"\b(?:installation|deployment|activation|rollout)\b(?:\s+\w+){0,8}\s+"
    r"(?:requir\w*|mandator\w*|necessar\w*)\b",
    re.IGNORECASE,
)
_DELIVERY_TARGET = re.compile(
    r"\b(?:merge|push|integrate|promote)\b[^.;!?]*?\b(?:to|into|onto)\s+"
    r"(?:(?:the )?branch )?(?P<target>[\w./-]+)",
    re.IGNORECASE,
)
_DESTINATION = re.compile(
    r"^(?:(?:deployment|delivery|publication) )?destination:\s*(.*)$", re.IGNORECASE
)
_SOURCE_DESTINATION = re.compile(
    r"(?:github|source|repository|develop)(?:\s+(?:source|repository|develop))?",
    re.IGNORECASE,
)
_PATH_DECLARATION = re.compile(
    r"^(?:(?:requested|allowed|target|tracked|new)[ \t]+)*(?:files?|paths?)[ \t]*:",
    re.IGNORECASE,
)
_LIST_MARKER = re.compile(r"^(?:[-+*]|\d+[.)])[ \t]+")
_FENCE = re.compile(r"^(`{3,}|~{3,})")
_EXCLUSIVE_EDIT = re.compile(
    r"\b(?:only (?:edit|modify|change|touch|create|update|fix|write)|"
    r"(?:edit|modify|change|touch|create|update|fix|write) only)\b|"
    r"\bonly\s*,?$", re.IGNORECASE
)
_CREATION = re.compile(r"\b(?:create|add|new|introduce|write)\b", re.IGNORECASE)
_SCOPE_JOIN = re.compile(
    r"(?:,\s*|\s+(?:and|then)\s+)(?=(?:optionally|optional|if (?:needed|necessary))\b)|"
    r"(?<=\bonly),\s*|"
    r"(?:,\s*|\s+(?:and|then)\s+)(?=(?:only\s+)?(?:create|add|introduce|write|"
    r"edit|update|modify|change|fix|see|leave|keep|preserve|do not)\b)",
    re.IGNORECASE,
)
_CLAUSE_SPLIT = re.compile(
    r"[.!?](?=\s|$)|;|\n[ \t]*\n|"
    r"\n(?=[ \t]*(?:[-#>*]+[ \t]+|[A-Za-z][\w -]{0,40}:))"
)
_REPOSITORY = re.compile(
    r"(?i)\brepository:\s*[\w.-]+/[\w.-]+|"
    r"https?://github\.com/[\w.-]+/[\w.-]+(?=\s|$)"
)
_LINEAR_REFERENCE = re.compile(
    r"^((?:references?|related issue|context):\s*\[[^\[\]]+\])"
    r"\(https://linear\.app/[\w-]+/issue/[\w-]+-\d+(?:/[\w%-]+)?\)$",
    re.IGNORECASE | re.ASCII,
)


def _expand_path_lists(text):
    lines = []
    declaration = None
    fence = None
    for line in text.splitlines():
        plain = line.strip().replace("**", "")
        marker = _FENCE.match(plain)
        if marker:
            if fence is None:
                fence = marker[0]
            elif marker[0].startswith(fence) and marker.end() == len(plain):
                fence = None
        item = _LIST_MARKER.match(plain)
        if declaration and item:
            header, replace_header = declaration
            if replace_header:
                lines.pop()
            # Require a path on every item just as on an inline declaration.
            lines.append(f"{header} {plain[item.end():]}")
            declaration = header, False
            continue
        header = re.sub(r"^#{1,6}[ \t]+", "", plain)
        declaration = (
            (header, True)
            if fence is None
            and not line.startswith(("    ", "\t"))
            and _PATH_DECLARATION.fullmatch(header)
            else None
        )
        lines.append(line)
    return "\n".join(lines)


def _clauses(text, *, path_lists=False):
    if path_lists:
        text = _expand_path_lists(text)
    cleaned = text.replace("’", "'").replace("**", "").replace("`", "")
    cleaned = re.sub(r"(?im)^\s*holds?:[ \t]*(?:none|no|n/a)\.?[ \t]*$", "", cleaned)
    cleaned = re.sub(r"\b(optionally|if needed|if necessary),\s+", r"\1 ", cleaned, flags=re.I)
    for clause in _CLAUSE_SPLIT.split(cleaned):
        flattened = " ".join(clause.split()).lstrip("-#>* ").strip()
        if flattened:
            # Retain the visible text for the authority and destination checks.
            yield _LINEAR_REFERENCE.sub(r"\1", flattened)


def production_scope_requested(text):
    """Retain production mentions outside a standalone deployment prohibition."""
    for clause in _CLAUSE_SPLIT.split(text):
        if re.search(r"\bproduction\b", clause, re.IGNORECASE):
            plain = _LIST_MARKER.sub("", clause.strip())
            if not _NEGATIVE_DEPLOYMENT.fullmatch(plain):
                return True
    return False


def _path_tokens(clause, repository=None):
    clause = _REPOSITORY.sub("", clause)
    if isinstance(repository, str) and repository:
        clause = re.sub(r"(?<![\w./-])" + re.escape(repository) + r"(?![\w./-])",
                        "", clause, flags=re.I)
    for token in re.findall(r"""[^\s,;:"'`()<>\[\]]+""", clause):
        token = token.rstrip(".!?")
        if token.casefold() in {"readme", "readme.md"}:
            yield "README.md"
            continue
        if token in {"and/or", "I/O", "CI/CD", "e.g", "i.e", "n/a", "N/A"}:
            continue
        if (
            "/" in token
            or "\\" in token
            or token in {"Makefile", "Dockerfile", "LICENSE", "CHANGELOG"}
            or re.search(r"\.[a-zA-Z][\w-]*$", token)
        ):
            yield token


def _editable(path, *, routed):
    # Ordinary qualification runs Python and documentation checks only. Even
    # lexical matches such as web/package.json belong to the frontend build.
    return safe_path(path, routed=routed) and (routed or not path.startswith("web/"))


def _named_paths(clauses, repository=None, *, routed=False):
    named = set()
    creatable = set()
    narrow = False
    limits = []
    for clause in clauses:
        if _OTHER_FILES.search(clause):
            narrow = True
        for part in _SCOPE_JOIN.split(_OTHER_FILES.sub("", clause)):
            paths = set(_path_tokens(part, repository))
            if _EXCLUSIVE_EDIT.search(part):
                limits.append(paths)
                narrow = True
            require(paths or not _PATH_DECLARATION.match(part))
            if paths:
                # Names in references and exclusions are never editable. Hold
                # the request rather than silently dropping ambiguous intent.
                require(not _REFERENCE.search(part))
                require(all(_editable(path, routed=routed) for path in paths))
                named.update(paths)
                if _CREATION.search(part):
                    creatable.update(paths)
    require(named or not narrow)
    require(all(named <= allowed for allowed in limits))
    return named, creatable


def _scope(work, files, text, *, repository=None, routed=False):
    named, creatable = _named_paths(_clauses(text, path_lists=True), repository, routed=routed)
    if not named:
        return {path for path in files if _editable(path, routed=routed)}
    for path in named - set(files):
        require(path in creatable)
        require((work / path).parent.is_dir() and not (work / path).exists())
    return named


# Classify authority and destination independently. A request for a change
# with an extra deliverable cannot be settled with only a repository receipt.
_REMOTE_STOP = re.compile(
    r"\b(?:local(?:ly)? (?:changes |edits |work )?only|"
    r"(?:keep|remain|stay)\b.{0,60}\blocal|no remote\b|"
    r"(?:publication|merg\w*|push\w*|delivery|execution|implementation|"
    r"changes?|edits?|pull requests?) (?:is |are )?(?:prohibited|forbidden|"
    r"denied|restricted|pending|not allowed)|(?:release|change) freeze)\b",
    re.I,
)
_BRANCH = re.compile(
    r"\b(?:(?:target |integration |base )?branch\s*[:=]|"
    r"(?:land|deliver|integrate|merge|push|publish|promote)\s+(?:on|to|onto|into)\b|"
    r"(?:on|to|onto|into) (?:the )?(?=[\w./-]+ branch\b))\s*"
    r"(?:the )?(?:branch )?([\w./-]+)",
    re.I,
)
_TRANSFER = re.compile(
    r"\b(?:copy|move|transfer|export|deliver|forward|mirror|sync|share|send|post|"
    r"notify|message|announce|upload|distribute|e-?mail)\b",
    re.I,
)
_ARTIFACT = re.compile(
    r"\b(?:create|publish|cut|build|make|ship|generate|attach|tag|deliver|issue|"
    r"provide|produce|distribute)\b.{0,80}\b(?:release|tarball|package|artifact|binary|"
    r"installer|container image|archive|tag|attachment)\b|"
    r"\battach\b.{1,80}\bto (?:this|the) (?:linear )?(?:issue|ticket)\b",
    re.I,
)
_LIVE = re.compile(
    r"\b(?:live (?:on|in|site|service)|github (?:pages|releases?)|"
    r"(?:public|production|live) (?:homepage|website|dashboard)|"
    r"(?:must|ensure|verify|confirm|require\w*|needs?)\b.{0,100}\b"
    r"(?:deployed|installed|visible|running|runs|active|live|available)|"
    r"(?:installation|deployment|activation|rollout)(?: is)? (?:needed|necessary|mandatory))\b",
    re.I,
)
_CONSUMER = (
    r"(?:ui|user interface|browser|dashboard|front[ -]?end|consumer|preview|"
    r"(?:web|installed|running|authenticated|signed[ -]in|logged[ -]in) app(?:lication)?)"
)
_CONSUMER_ACTION = re.compile(
    r"\b(?:verify|confirm|validate|demonstrate|exercise|prove|observe|ensure|show|capture|"
    r"acceptance|verification|evidence)\b|"
    r"(?:^|\b(?:and|then|also|please|must) )(?:test|check|inspect|open)\b",
    re.I,
)
_CONSUMER_TARGET = re.compile(rf"\b{_CONSUMER}\b", re.I)
_CONSUMER_REQUIREMENT = re.compile(
    r"\b(?:take|capture|provide|attach|include|supply|record) (?:a |the )?screenshots?\b|"
    rf"\b{_CONSUMER} (?:must|shall|needs? to|(?:verification|acceptance|proof|evidence) "
    r"(?:is |will be )?(?:required|needed|mandatory))\b|"
    rf"(?:^|\b(?:requires?|provide|obtain|perform|record|capture) )(?:the )?{_CONSUMER} "
    r"(?:verification|acceptance|proof|evidence)\b",
    re.I,
)
_CONSUMER_GUIDANCE = re.compile(
    r"^(?:explain|describe|document|outline|clarify)\b(?!.*(?:,|\b(?:and|then|also|afterwards)\b))",
    re.I,
)
_NO_CONSUMER_CHECK = re.compile(
    rf"no {_CONSUMER} (?:verification|acceptance|proof|evidence) (?:is )?(?:required|needed)|"
    rf"{_CONSUMER} (?:verification|acceptance|proof|evidence) is (?:optional|not required)",
    re.I,
)
_OFFLINE_CONSUMER_TEST = re.compile(
    r"(?:(?:update|edit) file and )?(?:verify|confirm|check) (?:the )?"
    r"(?:(?:ui|browser|consumer) mock|mock (?:ui|browser|consumer)(?: request| response)?) "
    r"(?:using|with|in) (?:offline )?unit tests?|"
    r"(?:add|update) (?:unit )?tests? (?:that|to) verify (?:ui|browser|consumer) behavio[u]?r(?: in file)?",
    re.I,
)
_TEST_VERIFICATION = re.compile(
    r"(?:(?:acceptance(?: criteria)?|verification):\s*)?"
    r"(?:verify|confirm|ensure) (?:that )?(?:the )?"
    r"(?:example|sample|command|script) (?:runs|works|passes) "
    r"(?:in|under|with) (?:the )?(?:(?:offline|local|unit|integration|regression) )?(?:tests?|ci)",
    re.IGNORECASE,
)
_DOCUMENT = re.compile(
    r"^(?:explain|describe|document|outline|clarify) (?:how to |the )?"
    r"(?:install\w*|deploy\w*|releas\w*|upgrad\w*)\b",
    re.I,
)
_WAIVER = re.compile(
    r"no (?:approval|manual review|human approval) (?:is )?(?:required|needed|necessary)",
    re.I,
)
_DEPENDENCY_PROMPT = re.compile(
    r"record any permissions?, operational holds? or pending operations?", re.I
)


def template_has_outcome(description):
    """Check the outcome of a generic title without counting the form's prompts."""
    description = description.replace("\r\n", "\n")
    outcome = re.search(r"(?ims)^##[ \t]+Outcome[ \t]*\n(.*?)(?=^##[ \t]|\Z)", description)
    if not outcome:
        # An answered dependency section alone cannot make the form actionable.
        return not re.search(r"(?im)^##[ \t]+(?:outcome|scope and owner|dependencies and holds|"
                             r"acceptance|evidence)[ \t]*$", description) and not any(
            _DEPENDENCY_PROMPT.fullmatch(c) for c in _clauses(description)
        )
    prompt = re.compile(
        r"^(?:who benefits and what|describe (?:expected and observed|the decision,)|"
        r"record impact,|state the claim,|identify the candidate revision,)", re.I
    )
    return any(len(c.split()) >= 4 and not prompt.match(c) for c in _clauses(outcome[1]))


def _external(clause):
    # A filename can contain an imperative such as "deploy". Classify the
    # surrounding prose separately, preserving a nonempty object for verbs
    # and destinations. Scope and required-path checks use the original text.
    clause = re.sub(
        r"(?<![\w./-])[\w./-]+\.[a-zA-Z]+(?![\w./-])",
        lambda match: "file" if safe_path(match[0], routed=True) else match[0],
        clause,
    )
    clause = ", ".join(
        part.strip()
        for part in clause.split(",")
        if not _NEGATIVE_EXTERNAL.fullmatch(part.strip())
        and not _NEGATIVE_DEPLOYMENT.fullmatch(part.strip())
    )
    if not clause:
        return False
    if _TEST_VERIFICATION.fullmatch(clause):
        return False
    if not (_CONSUMER_GUIDANCE.match(clause) or _NO_CONSUMER_CHECK.fullmatch(clause)
            or _OFFLINE_CONSUMER_TEST.fullmatch(clause)):
        action = _CONSUMER_ACTION.search(clause)
        if _CONSUMER_REQUIREMENT.search(clause) or (
            action and _CONSUMER_TARGET.search(clause, action.end())
        ):
            return True
    if _DOCUMENT.match(clause) and not re.search(
        r"\b(?:and|then|also|afterwards)\b", clause, re.I
    ):
        return False
    if re.search(
        r"\b(?:pr|pull request) (?:to|against|targeting) (?!develop\b)|"
        r"\b(?:merge|push|promote|deliver)\b.*\bmain\b",
        clause,
        re.I,
    ):
        return True
    if _LIVE.search(clause) or _ARTIFACT.search(clause):
        return True
    for branch in _BRANCH.finditer(clause):
        name = branch[1].lower().rstrip(".")
        if name == "github" and branch[0].lower().startswith("publish "):
            continue
        if name != "develop":
            return True
    if _TRANSFER.search(clause) and re.search(
        r"^(?:please )?(?:share|send|notify|copy|deliver|export|forward|message|post|upload)\b|"
        r"\b(?:and|then|also) (?:copy|move|transfer|export|deliver|forward|mirror|sync|share|"
        r"send|post|notify|message|announce|upload|distribute|e-?mail)\b|"
        r"\b(?:to|via|with|into) (?:the team|me|our|google|a channel|customers?|users?)\b",
        clause,
        re.I,
    ):
        return True
    declared = _DESTINATION.fullmatch(clause)
    if declared:
        return not _SOURCE_DESTINATION.fullmatch(declared.group(1))
    targets = _DELIVERY_TARGET.finditer(clause)
    return bool(
        _EXTERNAL.search(clause) or _EXTERNAL_REQUIREMENT.search(clause)
    ) or any(match["target"].rstrip(".").lower() != "develop" for match in targets)


def request_hold(text, *, repository=None, routed=False):
    """Block unsafe edit scopes and delivery beyond the authority of this lane."""
    for clause in _clauses(text):
        # The native template asks the writer to report dependencies. Only
        # the standalone prompt is neutral. Evaluate every actual condition.
        if _WAIVER.fullmatch(clause) or _DEPENDENCY_PROMPT.fullmatch(clause):
            continue
        instruction = _OTHER_FILES.sub("", clause)
        if _REMOTE_STOP.search(instruction):
            return True
        if re.fullmatch(
            r"confirm (?:that )?(?:all )?(?:tests|checks|ci) pass(?:es)?(?: before merging)?",
            instruction,
            re.I,
        ):
            continue
        if (
            _DENIED.search(instruction)
            or _REVIEW_GATE.search(instruction)
            or (_AUTHORITY.search(instruction) and _CONDITION.search(instruction))
            or (
                _EXCLUSIVE_CONDITION.search(instruction)
                and not _ROUTINE_CHECK.search(instruction)
            )
            or _DELIVERY_RESTRICTION.search(instruction)
            or _external(instruction)
        ):
            return True
    try:
        named, _ = _named_paths(_clauses(text, path_lists=True), repository, routed=routed)
    except Hold:
        return True
    return contract(text, named, repository=repository, routed=routed) == "mixed"


def required_paths(text, *, repository=None):
    """Treat named edits as required unless their clause is explicitly optional."""
    required = set()
    for clause in _clauses(text, path_lists=True):
        for part in _SCOPE_JOIN.split(clause):
            if not re.search(
                r"\b(?:optionally|optional|if (?:needed|necessary))\b", part, re.I
            ):
                required.update(_path_tokens(part, repository))
    return required


def contract(text, changed, *, repository=None, routed=False):
    if not required_paths(text, repository=repository) <= set(changed):
        return "incomplete"
    clauses = tuple(_clauses(text))
    if any(_external(clause) for clause in clauses):
        return "external"
    service = False
    instructions = False
    for path in changed:
        if not routed and path.startswith("web/"):
            return "external"
        service |= path.startswith("src/uif/")
        instructions |= path == "AGENTS.md" or path.startswith(
            ("docs/agents/", ".agents/")
        )
    if service and (
        instructions
        or any(
            _NEGATIVE_EXTERNAL.fullmatch(part) or _NEGATIVE_DEPLOYMENT.fullmatch(part)
            for clause in clauses
            for part in map(str.strip, clause.split(","))
        )
    ):
        return "mixed"
    if service:
        return "service"
    if instructions:
        return "instructions"
    return "source"
