"""G2: detect synthetic / fabricated data generation in run_python code.

The Pleiades / HD 209458 b reviewer saw the AI bypass the zero-fabrication
gate by writing Python code that ITSELF generated the "data", then citing
the numbers from its own output.  The contract in G1 (`data_source`) puts
declaration responsibility on the AI — this module verifies the declaration
against the actual code body.

Three verdicts:
- ``clean``      : no red flags.  Legitimate MCMC / bootstrap use is fine.
- ``suspicious`` : some red flags, but the code also reads real data.
- ``synthetic``  : clearly fabricates data with no real-data inputs.

The LLM's declared ``data_source`` is checked against ``verdict``:
- declared real source AND verdict == "synthetic"  → contract violation
- declared real source AND verdict == "suspicious" → downgrade to SYNTHETIC
- declared ``none_not_analyzing_real_data``        → always SYNTHETIC (G1.3)

See tests/test_synthetic_code_detector.py for canonical fixtures.
"""

from __future__ import annotations

import ast
import re
from dataclasses import dataclass, field
from typing import Literal

Verdict = Literal["clean", "suspicious", "synthetic", "inert"]


@dataclass
class DetectionResult:
    verdict: Verdict
    has_np_random: bool = False
    has_time_linspace: bool = False
    has_schematic_phase_curve: bool = False
    has_constant_redshift_sequence: bool = False
    has_large_literal_array: bool = False
    suspicious_keywords: list[str] = field(default_factory=list)
    reads_real_data: bool = False
    reads_time_series_data: bool = False
    legitimate_random_context: bool = False
    actual_mcmc_usage: bool = False  # PART Y Batch 3
    notes: list[str] = field(default_factory=list)


# Functions / modules whose presence legitimises np.random usage — MCMC,
# bootstrap, dynesty, etc. all need genuine random numbers.
#
# PART Y Batch 3: split into "module name" (just imported / referenced) vs
# "actual usage" (an MCMC sampler or bootstrap routine is genuinely called).
# Bare `import emcee` should NOT exempt np.random.normal — the audit found
# AI agents writing `import emcee` then fabricating data with np.random and
# never calling any sampler.
_LEGIT_RANDOM_MODULE_NAMES = {
    "emcee", "dynesty", "ultranest", "arviz", "pymc", "pymc3",
    "mcmc", "MCMC",
}
_LEGIT_RANDOM_USAGE_NAMES = {
    "EnsembleSampler", "NestedSampler", "sample_prior",
    "bootstrap", "resample", "permute", "jackknife",
    "run_mcmc", "sample",
}
_LEGIT_RANDOM_IDENTIFIERS = _LEGIT_RANDOM_MODULE_NAMES | _LEGIT_RANDOM_USAGE_NAMES
# ``sample`` is also an everyday name (``df.sample``, a local helper).  It
# only counts as sampler usage when a sampler package is actually imported.
_GENERIC_USAGE_NAMES = {"sample"}
_SAMPLER_PACKAGES = {
    "emcee", "dynesty", "ultranest", "arviz", "pymc", "pymc3", "numpyro",
    "zeus", "nautilus", "pocomc", "cobaya", "bilby", "nestle",
}
# A locally defined ``bootstrap`` / ``resample`` only vouches for the RNG in
# the cell when its body really draws resampling indices.
_RESAMPLING_PRIMITIVES = {
    "choice", "choices", "randint", "integers", "permutation", "shuffle",
    "resample", "sample",
}

# Real-data reader helpers — their presence indicates the code IS working
# on actual observational data, even if it also generates some randomness.
_REAL_DATA_READERS = {
    "get_search_results", "get_adql_results", "get_adql_result_sets",
    "get_cached_results", "load_fits", "load_votable", "load_csv",
    "fits.open", "Table.read", "pd.read_csv", "pd.read_parquet",
    "lightkurve.search_lightcurve", "astroquery",
    "search_lightcurve", "astro.search_lightcurve",
    "download_and_clean_lightcurve", "astro.download_and_clean_lightcurve",
    "transit_search", "astro.transit_search",
}

# RNG function names and the modules that expose them.  Used both by the
# getattr dynamic-access matcher and by visit_ImportFrom, so that a plain
# `from numpy.random import normal` (then a bare `normal(...)` call) is caught
# the same way `np.random.normal(...)` is — the most ordinary import form was
# the one gap left after the getattr/torch/jax/tf evasions were closed.
_RNG_FUNCTION_NAMES = {
    "random", "randn", "rand", "normal", "uniform", "gauss",
    "choice", "poisson", "randint", "standard_normal", "rvs",
    "normalvariate", "multivariate_normal", "lognormal",
}
_RNG_MODULE_NAMES = {
    "numpy.random", "numpy", "scipy.stats", "random",
    "torch", "jax.random", "tensorflow",
}

# Canonical (alias-resolved) module prefixes that are random-number sources.
# ``scipy.stats`` is deliberately absent: it is mostly deterministic
# statistics on real data, and its only generators (``.rvs``) are matched
# by name.
_RNG_MODULE_PREFIXES = ("numpy.random", "jax.random", "tensorflow.random", "secrets")
_STDLIB_RANDOM_NON_RNG = {"seed", "getstate", "setstate"}
_TORCH_RNG_NAMES = {
    "rand", "randn", "randint", "randperm", "normal", "bernoulli",
    "multinomial", "poisson", "rand_like", "randn_like",
}
_DYNAMIC_IMPORT_CALLS = {"__import__", "builtins.__import__", "importlib.import_module"}
_DYNAMIC_CODE_CALLS = {"exec", "eval", "compile", "builtins.exec", "builtins.eval"}
_INLINE_TEXT_BUFFERS = {"StringIO", "BytesIO", "io.StringIO", "io.BytesIO"}
_DEFAULT_ALIASES = {"np": "numpy", "pd": "pandas", "tf": "tensorflow"}

# Keyword / phrase blacklist.  Matched in comments, docstrings, and string
# literals.  Each ~doubles suspicion.
_SUSPICIOUS_KEYWORDS = [
    re.compile(r"\b(?:let'?s\s+)?simulate\b", re.IGNORECASE),
    re.compile(r"\bsynthetic\s+(?:data|lightcurve|spectrum|catalog)", re.IGNORECASE),
    re.compile(r"\b(?:mock|fake)\s+(?:data|lightcurve|spectrum)", re.IGNORECASE),
    re.compile(r"\bgenerate\s+(?:a\s+)?(?:realistic|synthetic|fake|mock|example)\s+\w+", re.IGNORECASE),
    re.compile(r"\bbased\s+on\s+known\s+parameters\b", re.IGNORECASE),
    re.compile(r"\b(?:MAST|Gaia|SDSS|VizieR|TESS).{0,40}(?:timing\s+out|timeout|unavailable|failed)", re.IGNORECASE),
    re.compile(r"\bwe(?:'re|\s+are)\s+going\s+to\s+(?:create|build|simulate)\s+(?:a|an)?\s*\w+\s+light\s*curve", re.IGNORECASE),
    re.compile(r"\bsince\s+(?:direct\s+)?(?:MAST|Gaia|SDSS|VizieR|TESS)\b.{0,40}(?:is\s+)?(?:timing|failing|unavailable)", re.IGNORECASE),
]


# Modules whose attributes include random-number generators.  An attribute
# reached on one of them through a name that cannot be read statically
# (``getattr(np, "ran" + "dom")``) cannot be vouched for.
_RNG_CAPABLE_MODULES = {
    "numpy", "numpy.random", "random", "torch", "jax", "jax.random",
    "tensorflow", "tensorflow.random", "scipy", "scipy.stats", "secrets",
}
_BLOCK_TERMINATORS = (ast.Return, ast.Raise, ast.Break, ast.Continue)
_EXIT_CALLS = {"exit", "quit", "sys.exit", "os._exit"}


def _static_truth(node: ast.AST) -> bool | None:
    """Truth value of a test written only with constants, else ``None``."""
    if isinstance(node, ast.Constant):
        return bool(node.value)
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.Not):
        inner = _static_truth(node.operand)
        return None if inner is None else not inner
    if isinstance(node, ast.BoolOp):
        values = [_static_truth(value) for value in node.values]
        decisive = not isinstance(node.op, ast.And)
        if any(value is decisive for value in values):
            return decisive
        return (not decisive) if all(value is not None for value in values) else None
    if (
        isinstance(node, ast.Compare)
        and len(node.ops) == 1
        and isinstance(node.left, ast.Constant)
        and isinstance(node.comparators[0], ast.Constant)
    ):
        left, right, op = node.left.value, node.comparators[0].value, node.ops[0]
        try:
            if isinstance(op, (ast.Eq, ast.Is)):
                return left == right
            if isinstance(op, (ast.NotEq, ast.IsNot)):
                return left != right
            if isinstance(op, ast.Lt):
                return left < right
            if isinstance(op, ast.LtE):
                return left <= right
            if isinstance(op, ast.Gt):
                return left > right
            if isinstance(op, ast.GtE):
                return left >= right
        except TypeError:
            return None
    return None


def _dotted_name(node: ast.AST) -> str:
    parts: list[str] = []
    cur = node
    while isinstance(cur, ast.Attribute):
        parts.append(cur.attr)
        cur = cur.value
    if isinstance(cur, ast.Name):
        parts.append(cur.id)
    return ".".join(reversed(parts))


class _Liveness:
    """Which nodes of a cell can run, and whether a produced value is read.

    Round-1 review item 5: a reader inside ``if False:``, in a function that
    is never called, after a ``return``, or whose return value is thrown
    away reads nothing the output can depend on, so it does not make a cell
    a real-data analysis.  This is a reachability and use check, not a data
    flow proof: a value that is read at least once counts as used.
    """

    def __init__(self, *, keep_uncalled_definitions: bool = False) -> None:
        self.keep_uncalled_definitions = keep_uncalled_definitions
        self.parents: dict[int, ast.AST] = {}
        self.dead: set[int] = set()
        self.loads: dict[str, int] = {}
        self.calls_by_name: dict[str, list[ast.Call]] = {}
        self.buffer_callables: set[str] = set(_INLINE_TEXT_BUFFERS)
        self.buffer_names: set[str] = set()
        self._trees: list[ast.AST] = []  # keeps node ids stable

    def add_tree(self, tree: ast.AST) -> None:
        self._trees.append(tree)
        for node in ast.walk(tree):
            for child in ast.iter_child_nodes(node):
                self.parents[id(child)] = node
        body = getattr(tree, "body", None)
        if isinstance(body, list):
            self._scan_block(body, dead=False)
        for node in ast.walk(tree):
            if isinstance(node, ast.IfExp):
                truth = _static_truth(node.test)
                if truth is not None:
                    self._mark_dead(node.orelse if truth else node.body)
            elif isinstance(node, ast.BoolOp):
                decisive = not isinstance(node.op, ast.And)
                for index, value in enumerate(node.values[:-1]):
                    if _static_truth(value) is decisive:
                        for skipped in node.values[index + 1 :]:
                            self._mark_dead(skipped)
                        break
        if not self.keep_uncalled_definitions:
            self._drop_unreferenced_definitions(tree)
        for node in ast.walk(tree):
            if id(node) in self.dead:
                continue
            if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load):
                self.loads[node.id] = self.loads.get(node.id, 0) + 1
            elif isinstance(node, ast.Call):
                name = (
                    node.func.id
                    if isinstance(node.func, ast.Name)
                    else node.func.attr if isinstance(node.func, ast.Attribute) else ""
                )
                if name:
                    self.calls_by_name.setdefault(name, []).append(node)
            elif isinstance(node, ast.ImportFrom) and node.module == "io":
                for alias in node.names:
                    if alias.name in {"StringIO", "BytesIO"}:
                        self.buffer_callables.add(alias.asname or alias.name)
            elif isinstance(node, ast.Import):
                for alias in node.names:
                    if alias.name == "io" and alias.asname:
                        self.buffer_callables.add(f"{alias.asname}.StringIO")
                        self.buffer_callables.add(f"{alias.asname}.BytesIO")
        for node in ast.walk(tree):
            value = getattr(node, "value", None)
            if isinstance(node, ast.Assign) and self._is_buffer_call(value):
                self.buffer_names.update(
                    target.id for target in node.targets if isinstance(target, ast.Name)
                )
            elif (
                isinstance(node, ast.withitem)
                and self._is_buffer_call(node.context_expr)
                and isinstance(node.optional_vars, ast.Name)
            ):
                self.buffer_names.add(node.optional_vars.id)

    def _mark_dead(self, node: ast.AST) -> None:
        for child in ast.walk(node):
            self.dead.add(id(child))

    def _scan_block(self, statements: list[ast.stmt], *, dead: bool) -> None:
        terminated = False
        for statement in statements:
            if dead or terminated:
                self._mark_dead(statement)
                continue
            self._scan_statement(statement)
            if isinstance(statement, _BLOCK_TERMINATORS) or (
                isinstance(statement, ast.Expr)
                and isinstance(statement.value, ast.Call)
                and _dotted_name(statement.value.func) in _EXIT_CALLS
            ):
                terminated = True

    def _scan_statement(self, statement: ast.stmt) -> None:
        if isinstance(statement, ast.If):
            truth = _static_truth(statement.test)
            self._scan_block(statement.body, dead=truth is False)
            self._scan_block(statement.orelse, dead=truth is True)
            return
        if isinstance(statement, ast.While):
            self._scan_block(
                statement.body, dead=_static_truth(statement.test) is False
            )
            self._scan_block(statement.orelse, dead=False)
            return
        for field_name in ("body", "orelse", "finalbody"):
            block = getattr(statement, field_name, None)
            if isinstance(block, list):
                self._scan_block(block, dead=False)
        for handler in getattr(statement, "handlers", None) or []:
            self._scan_block(handler.body, dead=False)
        for case in getattr(statement, "cases", None) or []:
            self._scan_block(case.body, dead=False)

    def _drop_unreferenced_definitions(self, tree: ast.AST) -> None:
        """Mark functions nobody mentions; decorated ones may be registered."""
        definitions = [
            node
            for node in ast.walk(tree)
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
            and not node.decorator_list
        ]
        if not definitions or len(definitions) > 200:
            return
        own_nodes = {
            id(definition): {id(child) for child in ast.walk(definition)}
            for definition in definitions
        }
        for _ in range(len(definitions) + 1):
            changed = False
            for definition in definitions:
                if id(definition) in self.dead:
                    continue
                name = definition.name
                owner = self.parents.get(id(definition))
                if (
                    name.startswith("__")
                    and name.endswith("__")
                    and isinstance(owner, ast.ClassDef)
                ):
                    # Special methods run when the class is used.
                    name = owner.name
                own = own_nodes[id(definition)]
                mentioned = any(
                    (isinstance(node, ast.Name) and node.id == name)
                    or (isinstance(node, ast.Attribute) and node.attr == name)
                    or (isinstance(node, ast.Constant) and node.value == name)
                    for node in ast.walk(tree)
                    if id(node) not in self.dead and id(node) not in own
                )
                if not mentioned:
                    self.dead.update(own)
                    changed = True
            if not changed:
                break

    def _is_buffer_call(self, node: ast.AST | None) -> bool:
        return isinstance(node, ast.Call) and _dotted_name(node.func) in self.buffer_callables

    def call_reads_inline_buffer(self, node: ast.Call) -> bool:
        """True when the "file" a reader is given is text built in the cell."""
        for argument in [*node.args, *(keyword.value for keyword in node.keywords)]:
            if self._is_buffer_call(argument):
                return True
            if isinstance(argument, ast.Name) and argument.id in self.buffer_names:
                return True
        return False

    def is_live(self, node: ast.AST) -> bool:
        return id(node) not in self.dead

    def _targets_are_read(self, targets: list[ast.AST]) -> bool:
        for target in targets:
            for node in ast.walk(target):
                if isinstance(node, (ast.Attribute, ast.Subscript)):
                    return True  # stored into an object; not followed further
                if isinstance(node, ast.Name) and self.loads.get(node.id, 0) > 0:
                    return True
        return False

    def value_is_used(
        self,
        node: ast.AST,
        *,
        keep_discarded: bool = False,
        follow_bindings: bool = True,
        _depth: int = 0,
    ) -> bool:
        """Does anything read the value this expression produces?

        With ``follow_bindings=False`` a value bound to a name counts as
        used; only a bare expression statement is a discard.
        """
        current = node
        inside_arguments = False
        for _ in range(200):
            parent = self.parents.get(id(current))
            if parent is None:
                return True
            if isinstance(parent, ast.Expr):
                return keep_discarded or inside_arguments
            if isinstance(parent, (ast.Assign, ast.AnnAssign, ast.AugAssign, ast.NamedExpr)):
                if parent.value is not current or not follow_bindings:
                    return True
                targets = (
                    parent.targets if isinstance(parent, ast.Assign) else [parent.target]
                )
                return self._targets_are_read(targets)
            if isinstance(parent, ast.withitem):
                if parent.context_expr is not current or not follow_bindings:
                    return True
                return parent.optional_vars is not None and self._targets_are_read(
                    [parent.optional_vars]
                )
            if isinstance(parent, (ast.For, ast.AsyncFor)):
                if parent.iter is not current or not follow_bindings:
                    return True
                return self._targets_are_read([parent.target])
            if isinstance(parent, ast.Return):
                return self._result_of_enclosing_function_is_used(
                    parent,
                    keep_discarded=keep_discarded,
                    follow_bindings=follow_bindings,
                    depth=_depth,
                )
            if isinstance(parent, ast.stmt):
                return True
            if isinstance(parent, ast.Call) and current is not parent.func:
                inside_arguments = True
            current = parent
        return True

    def _result_of_enclosing_function_is_used(
        self, node: ast.AST, *, keep_discarded: bool, follow_bindings: bool, depth: int
    ) -> bool:
        current: ast.AST | None = node
        while current is not None and not isinstance(
            current, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)
        ):
            current = self.parents.get(id(current))
        if not isinstance(current, (ast.FunctionDef, ast.AsyncFunctionDef)) or depth >= 4:
            return True
        calls = self.calls_by_name.get(current.name) or []
        if not calls:
            return True  # only passed around as a value; not followed
        return any(
            self.value_is_used(
                call,
                keep_discarded=keep_discarded,
                follow_bindings=follow_bindings,
                _depth=depth + 1,
            )
            for call in calls
        )

    def reference_is_live_read(
        self,
        node: ast.AST,
        *,
        keep_discarded: bool = False,
        follow_bindings: bool = False,
    ) -> bool:
        """Is this ``Name`` / ``Attribute`` reference a read that can matter?"""
        if id(node) in self.dead:
            return False
        current = node
        while True:
            parent = self.parents.get(id(current))
            if isinstance(parent, ast.Attribute) and parent.value is current:
                current = parent
                continue
            break
        if isinstance(parent, ast.Call) and parent.func is current:
            if self.call_reads_inline_buffer(parent):
                return False
            current = parent
        return self.value_is_used(
            current, keep_discarded=keep_discarded, follow_bindings=follow_bindings
        )


def live_read_reference_names(
    code: str,
    *,
    side_effect_names: frozenset[str] | set[str] = frozenset(),
    follow_bindings: bool = False,
) -> set[str] | None:
    """Identifiers and attribute names a cell references where it matters.

    A name is returned when live code references it and the value produced
    there is not thrown away; a call that is given an in-memory text buffer
    as its "file" is not a read.  A value bound to a name counts as kept
    (a later cell of the session may read it) unless ``follow_bindings``
    asks for a load of that name in this cell.  ``side_effect_names`` are
    helpers whose call does the work itself, so a discarded return value
    still counts.  An import contributes the imported name and its module
    when the bound alias is used.  ``None`` when the code does not parse.
    """
    try:
        tree = ast.parse(code)
    except SyntaxError:
        return None
    except (ValueError, RecursionError, MemoryError):
        return set()
    liveness = _Liveness()
    names: set[str] = set()
    try:
        liveness.add_tree(tree)
        for node in ast.walk(tree):
            if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load):
                name = node.id
            elif isinstance(node, ast.Attribute):
                name = node.attr
            else:
                continue
            if name not in names and liveness.reference_is_live_read(
                node,
                keep_discarded=name in side_effect_names,
                follow_bindings=follow_bindings,
            ):
                names.add(name)
        for node in ast.walk(tree):
            if not liveness.is_live(node):
                continue
            if isinstance(node, ast.Import):
                for alias in node.names:
                    if (alias.asname or alias.name.split(".", 1)[0]) in names:
                        names.add(alias.name)
                        names.add(alias.name.split(".", 1)[0])
            elif isinstance(node, ast.ImportFrom):
                for alias in node.names:
                    if (alias.asname or alias.name) in names:
                        names.add(alias.name)
                        if node.module:
                            names.add(node.module)
                            names.add(node.module.split(".", 1)[0])
    except RecursionError:
        return set()
    return names


_DEFINITION_STATEMENTS = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)
_LITERAL_NODES = (
    ast.Constant, ast.List, ast.Tuple, ast.Set, ast.Dict, ast.UnaryOp,
    ast.USub, ast.UAdd, ast.Load,
)


def reader_helper_definitions(
    code_blocks: list[str], reader_names: set[str] | frozenset[str]
) -> set[str]:
    """Top-level functions and classes of these cells that reach a reader.

    A definition qualifies when its body mentions one of ``reader_names`` or
    another qualifying definition.  Defining such a helper reads nothing;
    the caller decides whether some cell really calls it.
    """
    definitions: list[ast.AST] = []
    for block in code_blocks:
        try:
            tree = ast.parse(block)
        except (SyntaxError, ValueError, RecursionError, MemoryError):
            continue
        definitions.extend(
            statement for statement in tree.body
            if isinstance(statement, _DEFINITION_STATEMENTS)
        )
    helpers: set[str] = set()
    for _ in range(len(definitions) + 1):
        reached = set(reader_names) | helpers
        grown = {
            definition.name
            for definition in definitions
            if definition.name not in helpers
            and any(
                (isinstance(node, ast.Name) and node.id in reached)
                or (isinstance(node, ast.Attribute) and node.attr in reached)
                for child in ast.iter_child_nodes(definition)
                for node in ast.walk(child)
            )
        }
        if not grown:
            break
        helpers |= grown
    return helpers


def is_definition_only_cell(code: str) -> bool:
    """True when running the cell executes nothing but definitions.

    Functions, classes, imports, docstrings, ``pass`` and names bound to
    literal constants.  Such a cell prints nothing and reads nothing.
    """
    try:
        tree = ast.parse(code)
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        return False
    has_definition = False
    for statement in tree.body:
        if isinstance(statement, _DEFINITION_STATEMENTS):
            if statement.decorator_list:
                return False  # a decorator runs code when the cell runs
            has_definition = True
        elif isinstance(statement, (ast.Import, ast.ImportFrom, ast.Pass)):
            continue
        elif isinstance(statement, ast.Expr) and isinstance(statement.value, ast.Constant):
            continue
        elif (
            isinstance(statement, ast.Assign)
            and all(isinstance(target, ast.Name) for target in statement.targets)
            and all(isinstance(node, _LITERAL_NODES) for node in ast.walk(statement.value))
        ):
            continue
        else:
            return False
    return has_definition


def code_reader_liveness(
    tree: ast.AST, *, keep_uncalled_definitions: bool = False
) -> _Liveness:
    """Liveness view of a parsed cell, for callers that walk it themselves.

    ``keep_uncalled_definitions`` treats the body of a function this cell
    defines but never calls as reachable (a later cell may call it).
    """
    liveness = _Liveness(keep_uncalled_definitions=keep_uncalled_definitions)
    liveness.add_tree(tree)
    return liveness


class _CodeVisitor(ast.NodeVisitor):
    """Walk the AST once, collecting the features we care about."""

    def __init__(self) -> None:
        self.np_random_calls: list[str] = []  # np.random.normal etc.
        self.linspace_calls: list[str] = []   # np.linspace / np.arange
        self.time_axis_builder_calls: list[str] = []  # pd.date_range etc.
        self.real_data_reader_calls: list[str] = []
        self.time_series_reader_calls: list[str] = []
        self.legit_random_refs: list[str] = []
        self.legit_random_actual_usages: list[str] = []  # PART Y Batch 3
        self.manual_bootstrap_usages: list[str] = []
        self.suspicious_var_names: list[str] = []
        self.constant_redshift_sequences: list[str] = []
        self.phase_axis_generators: list[str] = []
        self.schematic_curve_assignments: list[str] = []
        self.large_literal_arrays: list[str] = []  # PART Y Batch 3
        # Alias resolution (audit 2026-12): ``import numpy.random as r``,
        # ``from numpy import random as rnd``, ``r = np.random`` and dynamic
        # imports all name the same generators as ``np.random``.
        self.aliases: dict[str, str] = dict(_DEFAULT_ALIASES)
        self.imported_modules: set[str] = set()
        self.local_definitions: dict[str, ast.AST] = {}
        self.locally_bound_names: set[str] = set()
        self.discarded_calls: set[int] = set()
        self.liveness = _Liveness()
        # Constant strings a name can hold ("ran" + "dom", a loop over a list
        # of literals); ``None`` once any binding cannot be read statically.
        self.string_bindings: dict[str, set[str] | None] = {}
        self._nested_depth = 0

    def _fold_strings(self, node: ast.AST | None, _depth: int = 0) -> set[str] | None:
        """Every constant string an expression can evaluate to, else ``None``."""
        if node is None or _depth > 8:
            return None
        if isinstance(node, ast.Constant):
            return {node.value} if isinstance(node.value, str) else None
        if isinstance(node, ast.Name):
            return self.string_bindings.get(node.id)
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
            left = self._fold_strings(node.left, _depth + 1)
            right = self._fold_strings(node.right, _depth + 1)
            if left is None or right is None or len(left) * len(right) > 64:
                return None
            return {head + tail for head in left for tail in right}
        if isinstance(node, ast.JoinedStr):
            folded = {""}
            for part in node.values:
                piece = self._fold_strings(
                    part.value if isinstance(part, ast.FormattedValue) else part,
                    _depth + 1,
                )
                if piece is None or len(folded) * len(piece) > 64:
                    return None
                folded = {head + tail for head in folded for tail in piece}
            return folded
        return None

    def _bind_strings(self, target: ast.AST, candidates: set[str] | None) -> bool:
        if not isinstance(target, ast.Name):
            return False
        if target.id in self.string_bindings:
            known = self.string_bindings[target.id]
            merged = None if known is None or candidates is None else known | candidates
        else:
            merged = candidates
        if self.string_bindings.get(target.id, "unset") == merged:
            return False
        self.string_bindings[target.id] = merged
        return True

    def _collect_string_bindings(self, tree: ast.AST) -> None:
        for _ in range(4):
            changed = False
            for node in ast.walk(tree):
                if isinstance(node, ast.Assign):
                    folded = self._fold_strings(node.value)
                    for target in node.targets:
                        changed |= self._bind_strings(target, folded)
                elif isinstance(node, (ast.For, ast.AsyncFor, ast.comprehension)):
                    candidates: set[str] | None = None
                    if isinstance(node.iter, (ast.List, ast.Tuple, ast.Set)):
                        candidates = set()
                        for element in node.iter.elts:
                            folded = self._fold_strings(element)
                            if folded is None:
                                candidates = None
                                break
                            candidates |= folded
                    changed |= self._bind_strings(node.target, candidates)
                elif isinstance(node, (ast.AugAssign, ast.AnnAssign, ast.NamedExpr)):
                    changed |= self._bind_strings(node.target, None)
            if not changed:
                break

    def _dynamic_attribute(self, base: str, name_node: ast.AST | None) -> str:
        """Canonical path of ``base.<name>`` when the name is an expression."""
        if not base:
            return ""
        candidates = self._fold_strings(name_node)
        if candidates is None:
            # A name nobody can read statically on a module that has generators.
            return f"{base}.<dynamic>" if base in _RNG_CAPABLE_MODULES else ""
        chains = sorted(f"{base}.{name}" for name in candidates)
        return next((chain for chain in chains if self._canonical_is_rng(chain)), chains[0] if chains else "")

    def prepare(self, tree: ast.AST) -> None:
        """Collect aliases and local bindings before the main walk."""
        self.liveness.add_tree(tree)
        self._collect_string_bindings(tree)
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    self.imported_modules.add(alias.name)
                    self.imported_modules.add(alias.name.split(".", 1)[0])
                    if alias.asname:
                        self.aliases[alias.asname] = alias.name
            elif isinstance(node, ast.ImportFrom):
                module = node.module or ""
                if module:
                    self.imported_modules.add(module)
                    self.imported_modules.add(module.split(".", 1)[0])
                for alias in node.names:
                    if module and alias.name != "*":
                        self.aliases[alias.asname or alias.name] = f"{module}.{alias.name}"
            elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                self.local_definitions[node.name] = node
                self.locally_bound_names.add(node.name)
            elif isinstance(node, ast.Expr) and isinstance(node.value, ast.Call):
                self.discarded_calls.add(id(node.value))
        # ``r = np.random`` / ``f = r.normal`` / ``a, b = np, np.random``:
        # resolve to a fixed point so multi-hop chains are followed.
        for _ in range(4):
            changed = False
            for node in ast.walk(tree):
                pairs: list[tuple[ast.AST, ast.AST]] = []
                if isinstance(node, ast.Assign):
                    for target in node.targets:
                        pairs.append((target, node.value))
                elif isinstance(node, ast.AnnAssign) and node.value is not None:
                    pairs.append((node.target, node.value))
                elif isinstance(node, ast.NamedExpr):
                    pairs.append((node.target, node.value))
                for target, value in pairs:
                    if (
                        isinstance(target, (ast.Tuple, ast.List))
                        and isinstance(value, (ast.Tuple, ast.List))
                        and len(target.elts) == len(value.elts)
                    ):
                        items = list(zip(target.elts, value.elts, strict=True))
                    else:
                        items = [(target, value)]
                    for item_target, item_value in items:
                        if not isinstance(item_target, ast.Name):
                            continue
                        if isinstance(item_value, ast.Lambda):
                            self.locally_bound_names.add(item_target.id)
                            continue
                        resolved = self._canonical_chain(item_value)
                        if (
                            resolved
                            and resolved != item_target.id
                            and self._is_module_like(resolved)
                            and self.aliases.get(item_target.id) != resolved
                        ):
                            self.aliases[item_target.id] = resolved
                            changed = True
            if not changed:
                break

    def _is_module_like(self, chain: str) -> bool:
        root = chain.split(".", 1)[0]
        return (
            root in self.imported_modules
            or root in _DEFAULT_ALIASES.values()
            or root == "<dynamic_import>"
        )

    def _resolve_name(self, name: str, _seen: tuple[str, ...] = ()) -> str:
        resolved = self.aliases.get(name)
        if not resolved or resolved == name or name in _seen:
            return name
        head, _, rest = resolved.partition(".")
        if head != name:
            head = self._resolve_name(head, (*_seen, name))
        return f"{head}.{rest}" if rest else head

    def _constant_str(self, node: ast.AST | None) -> str | None:
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            return node.value
        return None

    def _canonical_chain(self, node: ast.AST, _depth: int = 0) -> str:
        """Alias-resolved dotted path of an expression, or "" if unknown.

        Follows import aliases, simple assignments, ``getattr(x, "name")``,
        ``vars(x)["name"]`` / ``x.__dict__["name"]``, ``sys.modules["m"]``
        and constant-argument dynamic imports.
        """
        if _depth > 12:
            return ""
        if isinstance(node, ast.Name):
            return self._resolve_name(node.id)
        if isinstance(node, ast.Attribute):
            base = self._canonical_chain(node.value, _depth + 1)
            if not base:
                return ""
            if node.attr == "__dict__":
                return base
            return f"{base}.{node.attr}"
        if isinstance(node, ast.Subscript):
            key = self._constant_str(node.slice)
            base_node = node.value
            if key is None:
                # A computed key only matters where it names a module
                # attribute: vars(m)[k], m.__dict__[k], sys.modules[k].
                if isinstance(base_node, ast.Call):
                    func = self._canonical_chain(base_node.func, _depth + 1)
                    if func in {"vars", "builtins.vars"} and base_node.args:
                        return self._dynamic_attribute(
                            self._canonical_chain(base_node.args[0], _depth + 1),
                            node.slice,
                        )
                    return ""
                if isinstance(base_node, ast.Attribute) and base_node.attr == "__dict__":
                    return self._dynamic_attribute(
                        self._canonical_chain(base_node, _depth + 1), node.slice
                    )
                if self._canonical_chain(base_node, _depth + 1) == "sys.modules":
                    modules = self._fold_strings(node.slice)
                    if modules is None:
                        return "<dynamic_import>"
                    return next(
                        (name for name in sorted(modules) if self._canonical_is_rng(name)),
                        sorted(modules)[0] if modules else "",
                    )
                return ""
            if isinstance(base_node, ast.Call):
                func = self._canonical_chain(base_node.func, _depth + 1)
                if func in {"vars", "builtins.vars"} and base_node.args:
                    base = self._canonical_chain(base_node.args[0], _depth + 1)
                    return f"{base}.{key}" if base else ""
                if func in {"globals", "locals", "builtins.globals", "builtins.locals"}:
                    return self.aliases.get(key, key)
                return ""
            base = self._canonical_chain(base_node, _depth + 1)
            if base == "sys.modules":
                return key
            return f"{base}.{key}" if base else ""
        if isinstance(node, ast.Call):
            func = self._canonical_chain(node.func, _depth + 1)
            if func in _DYNAMIC_IMPORT_CALLS and node.args:
                module = self._constant_str(node.args[0])
                if module is None:
                    return "<dynamic_import>"
                self.imported_modules.add(module)
                self.imported_modules.add(module.split(".", 1)[0])
                return module
            if func in {"getattr", "builtins.getattr"} and len(node.args) >= 2:
                base = self._canonical_chain(node.args[0], _depth + 1)
                name = self._constant_str(node.args[1])
                if name is None:
                    return self._dynamic_attribute(base, node.args[1])
                return f"{base}.{name}" if base and name else ""
        return ""

    def _canonical_is_rng(self, canonical: str) -> bool:
        if not canonical:
            return False
        if canonical == "<dynamic_import>" or canonical.startswith("<dynamic_import>."):
            return True
        if canonical.endswith(".<dynamic>") or ".<dynamic>." in canonical:
            return True
        for prefix in _RNG_MODULE_PREFIXES:
            if canonical == prefix or canonical.startswith(prefix + "."):
                return True
        if canonical.startswith("random.") and "random" in self.imported_modules:
            return canonical.split(".", 2)[1] not in _STDLIB_RANDOM_NON_RNG
        if canonical.startswith("torch.") and canonical.rsplit(".", 1)[-1] in _TORCH_RNG_NAMES:
            return True
        if canonical == "os.urandom" or canonical.endswith(".rvs"):
            return True
        if canonical.startswith("sklearn.datasets.make_"):
            return True
        return False

    def _attribute_chain(self, node: ast.AST) -> str:
        """Return a dotted chain like 'np.random.normal' if possible."""
        parts: list[str] = []
        cur = node
        while isinstance(cur, ast.Attribute):
            parts.append(cur.attr)
            cur = cur.value
        if isinstance(cur, ast.Name):
            parts.append(cur.id)
        return ".".join(reversed(parts))

    def _getattr_targets_rng(self, node: ast.Call) -> bool:
        """True when getattr(base, name) resolves to a random-number API."""
        if len(node.args) < 2:
            return False
        base = self._attribute_chain(node.args[0])
        if not base and isinstance(node.args[0], ast.Name):
            base = node.args[0].id
        name_arg = node.args[1]
        name_val = (
            name_arg.value
            if isinstance(name_arg, ast.Constant) and isinstance(name_arg.value, str)
            else ""
        )
        rng_bases = {
            "np", "numpy", "np.random", "numpy.random", "random",
            "torch", "jax", "jax.random", "tf", "tensorflow", "scipy.stats",
        }
        rng_names = {
            "random", "randn", "rand", "normal", "uniform", "gauss",
            "choice", "poisson", "randint", "standard_normal", "rvs",
            "normalvariate", "multivariate_normal", "lognormal",
        }
        if base in {"np.random", "numpy.random", "jax.random"}:
            return True
        if base in rng_bases and (name_val in rng_names or "random" in name_val):
            return True
        return False

    def visit_Call(self, node: ast.Call) -> None:
        chain = self._attribute_chain(node.func)
        if not chain and isinstance(node.func, ast.Name):
            chain = node.func.id
        # np.random.* / numpy.random.*
        if "np.random" in chain or "numpy.random" in chain:
            self.np_random_calls.append(chain)
        # PART Y Batch 3: scipy.stats.*.rvs / scipy.stats.norm.rvs etc. ARE
        # random number generation just like np.random. Audit found AI
        # agents writing `from scipy.stats import norm; norm.rvs(size=100)`
        # to bypass the np.random detector — count it the same way.
        if "scipy.stats" in chain or chain.endswith(".rvs"):
            self.np_random_calls.append(chain)
        elif isinstance(node.func, ast.Attribute) and node.func.attr == "rvs":
            # ``norm(0, 1).rvs(5)`` / ``n(0, 1).rvs(5)``: the frozen
            # distribution is a call, so the dotted chain above is empty.
            self.np_random_calls.append("rvs")
        # PART Y Batch 3: stdlib `random` module — random.gauss, random.uniform,
        # random.choice, etc. Same fabrication risk as np.random.
        if chain.startswith("random."):
            tail = chain.split(".", 1)[1]
            if tail in {
                "random", "uniform", "gauss", "normalvariate", "choice",
                "sample", "shuffle", "randint", "betavariate",
                "lognormvariate", "expovariate", "vonmisesvariate",
                "weibullvariate", "triangular", "paretovariate",
                "gammavariate",
            }:
                self.np_random_calls.append(chain)
        # PART AD: GPU / array-framework RNGs — torch / jax / tensorflow ship
        # their own generators that the np.random / scipy / stdlib matchers miss.
        if (
            (chain.startswith("torch.") and chain.rsplit(".", 1)[-1] in {
                "rand", "randn", "randint", "randperm", "normal", "bernoulli",
                "multinomial", "poisson", "rand_like", "randn_like",
            })
            or "jax.random" in chain
            or "tf.random" in chain
            or "tensorflow.random" in chain
        ):
            self.np_random_calls.append(chain)
        # PART AD: dynamic getattr access used to dodge the static matcher,
        # e.g. getattr(np, "random")(...) / getattr(np.random, "normal").
        if chain == "getattr" and self._getattr_targets_rng(node):
            self.np_random_calls.append("getattr<rng>")
        # Alias-resolved view of the same call: every spelling that reaches a
        # generator counts exactly like the literal ``np.random.*`` form.
        canonical = self._canonical_chain(node.func)
        if self._canonical_is_rng(canonical):
            self.np_random_calls.append(f"alias<{canonical}>")
        # A dynamic import is itself an expression that may be an RNG module.
        if canonical in _DYNAMIC_IMPORT_CALLS and self._canonical_is_rng(
            self._canonical_chain(node)
        ):
            self.np_random_calls.append(f"dynamic_import<{self._canonical_chain(node)}>")
        # exec / eval / compile: analyse constant source like the cell itself;
        # source that cannot be read statically cannot be vouched for.
        if canonical in _DYNAMIC_CODE_CALLS:
            source = self._constant_str(node.args[0]) if node.args else None
            if source is None:
                self.np_random_calls.append(f"dynamic_code<{canonical}>")
            elif self._nested_depth < 3:
                try:
                    nested = ast.parse(source)
                except SyntaxError:
                    self.np_random_calls.append(f"dynamic_code<{canonical}>")
                else:
                    self._nested_depth += 1
                    try:
                        self.prepare(nested)
                        self.visit(nested)
                    finally:
                        self._nested_depth -= 1
        # np.linspace / np.arange — only flagged if used to build a "time"
        # axis (detected by surrounding usage, checked in run()).
        if chain in {"np.linspace", "numpy.linspace", "np.arange", "numpy.arange"}:
            self.linspace_calls.append(chain)
        # PART AD: pandas date_range is almost always a fabricated time axis.
        if chain in {"pd.date_range", "pandas.date_range"}:
            self.time_axis_builder_calls.append(chain)
        # Real-data readers.  Not a reader: a helper name the cell itself
        # redefines, a call whose result is thrown away, or a "file" that is
        # an inline text literal.
        root_name = chain.split(".", 1)[0] if chain else ""
        reads_inline_literal = any(
            isinstance(arg, ast.Call)
            and self._attribute_chain(arg.func) in _INLINE_TEXT_BUFFERS
            for arg in node.args
        ) or self.liveness.call_reads_inline_buffer(node)
        if (
            root_name not in self.locally_bound_names
            and id(node) not in self.discarded_calls
            and not reads_inline_literal
            # Unreachable, in a function nobody calls, or thrown away.  A
            # value bound to a name still counts here: the verdict below
            # already refuses to let such a read vouch for a random number.
            and self.liveness.is_live(node)
            and self.liveness.value_is_used(node, follow_bindings=False)
        ):
            for reader in _REAL_DATA_READERS:
                if reader in chain:
                    self.real_data_reader_calls.append(chain)
                    break
        if any(
            token in chain
            for token in (
                "search_lightcurve", "download_and_clean_lightcurve",
                "transit_search", "phase_fold", "plot_phase_folded",
                "lomb_scargle_period",
            )
        ):
            self.time_series_reader_calls.append(chain)
        if chain in {"get_cached_results", "astro.get_cached_results"} and node.args:
            first = node.args[0]
            if isinstance(first, ast.Constant) and str(first.value) == "latest_lightcurve":
                self.time_series_reader_calls.append("get_cached_results(latest_lightcurve)")
        # PART Y Batch 3: actual MCMC usage — distinguishing import vs call.
        # `EnsembleSampler(...)` / `bootstrap(...)` count; `import emcee` alone
        # does NOT (handled in visit_Import / visit_ImportFrom).
        last_attr = chain.rsplit(".", 1)[-1] if chain else ""
        if last_attr in _LEGIT_RANDOM_USAGE_NAMES and self._is_genuine_usage(chain, last_attr):
            self.legit_random_actual_usages.append(chain or last_attr)
        # A common bootstrap is written directly with
        # ``rng.choice(..., size=len(data), replace=True)`` rather than a
        # function named ``bootstrap``.  Recognise that narrow structure so
        # tightening the real-data+RNG rule below does not taint genuine
        # resampling.  The real-data-reader requirement is applied after the
        # whole tree has been visited; random choice from literals alone is
        # not enough.
        if last_attr == "choice":
            replace_true = any(
                kw.arg == "replace"
                and isinstance(kw.value, ast.Constant)
                and kw.value.value is True
                for kw in node.keywords
            )
            has_len_size = any(
                isinstance(child, ast.Call)
                and isinstance(child.func, ast.Name)
                and child.func.id == "len"
                for arg in node.args
                for child in ast.walk(arg)
            )
            if replace_true and has_len_size:
                self.manual_bootstrap_usages.append(chain or last_attr)
        # PART Y Batch 3: large literal arrays via np.array([many constants])
        # are fabricated data. Audit case: `np.array([0.5, 0.51, ..., 50 vals])`.
        if chain in {"np.array", "numpy.array", "np.asarray", "numpy.asarray"} and node.args:
            first = node.args[0]
            if isinstance(first, (ast.List, ast.Tuple)) and len(first.elts) >= 8:
                if all(
                    isinstance(el, ast.Constant) and isinstance(el.value, (int, float))
                    for el in first.elts
                ):
                    self.large_literal_arrays.append(f"{chain}([{len(first.elts)} const])")
        self.generic_visit(node)

    def _is_genuine_usage(self, chain: str, last_attr: str) -> bool:
        """Is this sampler/bootstrap-named call really what its name says?"""
        if last_attr in _GENERIC_USAGE_NAMES and not (
            self.imported_modules & _SAMPLER_PACKAGES
        ):
            return False
        if "." in chain:
            # ``df.resample("1D")`` is time binning on a data object, not a
            # random resampling routine from a library module.
            if last_attr == "resample":
                return self._is_module_like(self._canonical_chain_from_text(chain))
            return True
        definition = self.local_definitions.get(chain)
        if definition is None:
            return True
        # A local helper only counts when its body draws resampling indices
        # (or drives a real sampler); an empty stub named ``bootstrap`` does not.
        for child in ast.walk(definition):
            if isinstance(child, ast.Call):
                name = self._attribute_chain(child.func) or (
                    child.func.id if isinstance(child.func, ast.Name) else ""
                )
                tail = name.rsplit(".", 1)[-1]
                if tail in _RESAMPLING_PRIMITIVES and tail != chain:
                    return True
                if tail in {"EnsembleSampler", "NestedSampler", "run_mcmc"}:
                    return True
        return False

    def _canonical_chain_from_text(self, chain: str) -> str:
        head, _, rest = chain.partition(".")
        head = self._resolve_name(head)
        return f"{head}.{rest}" if rest else head

    def visit_Attribute(self, node: ast.Attribute) -> None:
        # A generator referenced without being called here (passed to map(),
        # functools.partial, a helper argument) is still a generator in use.
        canonical = self._canonical_chain(node)
        if self._canonical_is_rng(canonical):
            self.np_random_calls.append(f"ref<{canonical}>")
        self.generic_visit(node)

    def visit_Subscript(self, node: ast.Subscript) -> None:
        # vars(np)["random"] / np.__dict__["random"] / sys.modules["numpy.random"]
        canonical = self._canonical_chain(node)
        if self._canonical_is_rng(canonical):
            self.np_random_calls.append(f"subscript<{canonical}>")
        self.generic_visit(node)

    def _target_names(self, target: ast.AST) -> list[str]:
        if isinstance(target, ast.Name):
            return [target.id]
        if isinstance(target, ast.Tuple):
            out: list[str] = []
            for elt in target.elts:
                out.extend(self._target_names(elt))
            return out
        if isinstance(target, ast.Subscript):
            # df["z"] = ...
            sl = target.slice
            if isinstance(sl, ast.Constant) and isinstance(sl.value, str):
                return [sl.value]
        return []

    def _is_redshift_name(self, name: str) -> bool:
        lowered = name.lower()
        return lowered in {"z", "redshift", "zsp", "z_spec", "specz"} or "redshift" in lowered

    def _is_constant_numeric_sequence(self, node: ast.AST) -> bool:
        # [0.05] * n or np.full(n, 0.05) — a “constant-column” fake sample.
        if isinstance(node, ast.BinOp):
            if isinstance(node.op, ast.Mult):
                left = node.left
                if (
                    isinstance(left, ast.List)
                    and len(left.elts) == 1
                    and isinstance(left.elts[0], ast.Constant)
                    and isinstance(left.elts[0].value, (int, float))
                ):
                    return True
            # PART Y Batch 3: `np.zeros(N) + 0.5` / `np.ones(N) * 2.0` —
            # using zeros/ones as a constant column with an offset is still synthetic data.
            for child in (node.left, node.right):
                if isinstance(child, ast.Call):
                    inner_chain = self._attribute_chain(child.func)
                    if inner_chain in {
                        "np.zeros", "numpy.zeros",
                        "np.ones", "numpy.ones",
                        "np.full", "numpy.full",
                    }:
                        return True
        if isinstance(node, ast.Call):
            chain = self._attribute_chain(node.func)
            if chain in {"np.full", "numpy.full"} and len(node.args) >= 2:
                fill = node.args[1]
                return isinstance(fill, ast.Constant) and isinstance(fill.value, (int, float))
            # PART Y Batch 3: np.zeros(N) / np.ones(N) used as a constant
            # data column (audit: `np.zeros(100) + 0.01` style fabrication).
            if chain in {"np.zeros", "numpy.zeros", "np.ones", "numpy.ones"} and node.args:
                return True
        return False

    def visit_Assign(self, node: ast.Assign) -> None:
        target_names: list[str] = []
        for target in node.targets:
            target_names.extend(self._target_names(target))

        value_chain = self._call_chain_in_expr(node.value)
        for name in target_names:
            lowered = name.lower()
            if (
                ("phase" in lowered)
                and value_chain in {"np.linspace", "numpy.linspace", "np.arange", "numpy.arange"}
            ):
                self.phase_axis_generators.append(name)
            if (
                any(tok in lowered for tok in ("mag", "flux", "lightcurve", "curve"))
                and self._looks_like_analytic_curve(node.value)
            ):
                self.schematic_curve_assignments.append(name)

        if self._is_constant_numeric_sequence(node.value):
            for name in target_names:
                if self._is_redshift_name(name):
                    self.constant_redshift_sequences.append(name)
        self.generic_visit(node)

    def _call_chain_in_expr(self, node: ast.AST) -> str:
        if isinstance(node, ast.Call):
            return self._attribute_chain(node.func)
        return ""

    def _looks_like_analytic_curve(self, node: ast.AST) -> bool:
        """Heuristic for a plotted light/phase curve generated from formulas.

        This catches the R0 failure mode: code reads a real catalog row
        (period/amplitude) but then fabricates phase/magnitude arrays with
        np.linspace + np.interp/piecewise/where/sin/cos and presents that
        as a phase-folded observation.  Real time-series analysis normally
        calls phase_fold / lomb_scargle / download helpers and is exempt.
        """
        for child in ast.walk(node):
            if isinstance(child, ast.Call):
                chain = self._attribute_chain(child.func)
                if chain in {
                    "np.interp", "numpy.interp", "np.piecewise", "numpy.piecewise",
                    "np.where", "numpy.where", "np.sin", "numpy.sin",
                    "np.cos", "numpy.cos",
                }:
                    return True
            if isinstance(child, ast.Name) and child.id.lower() in {"phase", "phases", "phase_grid"}:
                return True
        return False

    def visit_Dict(self, node: ast.Dict) -> None:
        for key, val in zip(node.keys, node.values, strict=False):
            if (
                isinstance(key, ast.Constant)
                and isinstance(key.value, str)
                and self._is_redshift_name(key.value)
                and self._is_constant_numeric_sequence(val)
            ):
                self.constant_redshift_sequences.append(key.value)
        self.generic_visit(node)

    def visit_Name(self, node: ast.Name) -> None:
        if node.id in _LEGIT_RANDOM_IDENTIFIERS:
            self.legit_random_refs.append(node.id)
        resolved = self._resolve_name(node.id)
        if resolved != node.id and self._canonical_is_rng(resolved):
            self.np_random_calls.append(f"ref<{resolved}>")
        if any(
            node.id.startswith(p) for p in
            ("synthetic_", "fake_", "mock_", "sim_", "example_", "dummy_")
        ):
            self.suspicious_var_names.append(node.id)
        self.generic_visit(node)

    def visit_Import(self, node: ast.Import) -> None:
        for alias in node.names:
            if alias.name in _LEGIT_RANDOM_IDENTIFIERS:
                self.legit_random_refs.append(alias.name)
        self.generic_visit(node)

    def visit_ImportFrom(self, node: ast.ImportFrom) -> None:
        if node.module and node.module in _LEGIT_RANDOM_IDENTIFIERS:
            self.legit_random_refs.append(node.module)
        # `from numpy.random import normal` / `from scipy.stats import norm` /
        # `from numpy import random` — RNG pulled in via a from-import (possibly
        # aliased) is invisible to visit_Call, which only matches dotted chains.
        # Record it here as an np_random signal so the bare call still flags.
        module = node.module or ""
        for alias in node.names:
            if alias.name in _LEGIT_RANDOM_IDENTIFIERS:
                self.legit_random_refs.append(alias.name)
            if module in _RNG_MODULE_NAMES and (
                alias.name in _RNG_FUNCTION_NAMES
                or (module == "numpy" and alias.name == "random")
            ):
                self.np_random_calls.append(f"{module}.{alias.name}")
            # Generator factories and classes (default_rng, RandomState,
            # Random, SystemRandom, make_regression, ...) are not in the
            # function-name list above but are just as much a generator.
            elif self._canonical_is_rng(f"{module}.{alias.name}"):
                self.np_random_calls.append(f"{module}.{alias.name}")
        self.generic_visit(node)


def _is_inert_expr(node: ast.expr) -> bool:
    """True iff an expression is a pure literal computation — no name
    reads, no function calls.  Covers: Constant, BinOp over constants,
    UnaryOp over constants, nested tuples/lists of constants.
    """
    if isinstance(node, ast.Constant):
        return True
    if isinstance(node, ast.BinOp):
        return _is_inert_expr(node.left) and _is_inert_expr(node.right)
    if isinstance(node, ast.UnaryOp):
        return _is_inert_expr(node.operand)
    if isinstance(node, (ast.Tuple, ast.List, ast.Set)):
        return all(_is_inert_expr(el) for el in node.elts)
    return False


def _is_inert_stmt(node: ast.stmt) -> bool:
    """True iff a top-level statement is `print(<literal>...)` or a
    standalone literal expression.  Nothing else qualifies — no imports,
    assignments, loops, conditions, defs, or variable reads."""
    if not isinstance(node, ast.Expr):
        return False
    value = node.value
    if _is_inert_expr(value):
        return True
    if (
        isinstance(value, ast.Call)
        and isinstance(value.func, ast.Name)
        and value.func.id == "print"
        and all(_is_inert_expr(arg) for arg in value.args)
        and not value.keywords  # reject print(..., file=sys.stderr) forms
    ):
        return True
    return False


def _is_inert_code(tree: ast.Module) -> bool:
    """True iff EVERY top-level statement is inert (see above).  Empty
    code doesn't count — has nothing to diagnose.
    """
    if not tree.body:
        return False
    return all(_is_inert_stmt(stmt) for stmt in tree.body)


def analyze(code: str) -> DetectionResult:
    """Classify a run_python code string.  Never raises — returns
    verdict='clean' if the code can't be parsed (the sandbox will give
    the real SyntaxError later).
    """
    result = DetectionResult(verdict="clean")

    # Parse
    try:
        tree = ast.parse(code)
    except SyntaxError:
        result.notes.append("code has SyntaxError; detector skipped")
        return result
    except (ValueError, RecursionError, MemoryError) as exc:
        # Unparseable-but-not-a-syntax-error input (null bytes, pathological
        # nesting): it cannot be vetted, so it is not vouched for.
        result.verdict = "suspicious"
        result.notes.append(f"detector could not parse code: {type(exc).__name__}")
        return result

    # R5 O3: code consisting only of literal print / arithmetic statements
    # (diagnostic / smoke test) returns early with verdict='inert'. Even if
    # the AI declares data_source='none...', this kind of code is not data
    # synthesis — subprocess environment self-checks should not be flagged
    # with a SYNTHETIC banner.
    if _is_inert_code(tree):
        result.verdict = "inert"
        result.notes.append("code contains only literal output (inert/diagnostic)")
        return result

    visitor = _CodeVisitor()
    try:
        visitor.prepare(tree)
        visitor.visit(tree)
    except RecursionError:
        # Deeply nested expressions can exhaust the walker while still being
        # executable.  Unvetted code must not come back "clean".
        result.verdict = "suspicious"
        result.notes.append("detector recursion limit reached; code not vetted")
        return result

    result.has_np_random = bool(visitor.np_random_calls)
    result.reads_real_data = bool(visitor.real_data_reader_calls)
    result.reads_time_series_data = bool(visitor.time_series_reader_calls)
    result.legitimate_random_context = bool(visitor.legit_random_refs)
    result.actual_mcmc_usage = bool(visitor.legit_random_actual_usages) or bool(
        result.reads_real_data and visitor.manual_bootstrap_usages
    )
    result.has_constant_redshift_sequence = bool(visitor.constant_redshift_sequences)
    result.has_large_literal_array = bool(visitor.large_literal_arrays)
    if visitor.large_literal_arrays:
        result.notes.append(f"large_literal_arrays: {visitor.large_literal_arrays}")

    # np.linspace / np.arange are only suspicious when the variable
    # assigned holds the word "time" / "t" / "bjd" / "mjd" — cheap lexical
    # heuristic.  Otherwise they're common array helpers.
    if visitor.linspace_calls:
        # Scan lines that contain linspace/arange
        for line in code.split("\n"):
            lower = line.lower()
            if ("linspace" in lower or "arange" in lower) and re.search(
                r"\b(t|time|bjd|mjd|jd|days?|epochs?)\s*=\s*(?:np\.)?(?:linspace|arange)",
                lower,
            ):
                result.has_time_linspace = True
                break

    # PART AD: pandas date_range is a time-axis builder on its own — no
    # variable-name heuristic needed (date_range exists to make time series).
    if visitor.time_axis_builder_calls:
        result.has_time_linspace = True

    # Keyword / phrase scan across comments and string literals
    for pat in _SUSPICIOUS_KEYWORDS:
        m = pat.search(code)
        if m:
            result.suspicious_keywords.append(m.group(0))

    # Suspicious variable names
    if visitor.suspicious_var_names:
        result.notes.append(f"variables: {visitor.suspicious_var_names}")
    if visitor.constant_redshift_sequences:
        result.notes.append(f"constant_redshift_sequences: {visitor.constant_redshift_sequences}")
    if visitor.phase_axis_generators and visitor.schematic_curve_assignments and not result.reads_time_series_data:
        result.has_schematic_phase_curve = True
        result.notes.append(
            "schematic_phase_curve: phase axis plus analytic mag/flux curve without time-series reader"
        )

    # Classification
    hard_signals = 0
    if result.has_np_random:
        hard_signals += 1
    if result.has_time_linspace:
        hard_signals += 1
    if result.suspicious_keywords:
        hard_signals += 1
    if visitor.suspicious_var_names:
        hard_signals += 1
    if result.has_constant_redshift_sequence:
        hard_signals += 1
    if result.has_schematic_phase_curve:
        hard_signals += 1
    if result.has_large_literal_array:
        hard_signals += 1

    if hard_signals == 0:
        result.verdict = "clean"
    elif result.reads_real_data:
        # When real data is read, np.linspace + "synthetic/model" comments often
        # appear for plotting a comparison model curve and should not downgrade
        # a genuine analysis on keywords alone. The real danger is random/fake
        # generation mixed into real claims, or a catalog summary assembled into
        # a schematic phase curve that masquerades as a real folded light curve.
        if result.has_schematic_phase_curve:
            result.verdict = "suspicious"
        elif result.has_np_random and not result.actual_mcmc_usage:
            # Merely touching an archive/cache does not authenticate a random
            # number generated in the same cell.  Without a structurally
            # recognised MCMC/bootstrap call, the output must be non-claimable
            # even when RNG is the only hard signal.
            result.verdict = "suspicious"
        elif result.has_large_literal_array:
            # A real reader alongside a large literal array is rare: typically
            # the reader fetches a catalog while the literal array is a fabricated
            # comparison; mark as suspicious.
            result.verdict = "suspicious"
        else:
            result.verdict = "clean"
    elif result.actual_mcmc_usage:
        # PART Y Batch 3: an MCMC sampler / bootstrap was actually invoked (not
        # just imported). Tolerate 1 hard signal (usually np.random itself);
        # multiple signals still result in suspicious.
        result.verdict = "clean" if hard_signals <= 1 else "suspicious"
    else:
        # PART Y Batch 3: a bare `import emcee` / `import arviz` is no longer
        # exempt. Falls through to the else branch the same as having no legit context at all.
        if result.has_constant_redshift_sequence:
            result.verdict = "synthetic"
            return result
        if result.has_large_literal_array and result.has_np_random:
            # large literal array + random generation + no real data = synthetic
            result.verdict = "synthetic"
            return result
        # Random without any real-data anchor ⇒ synthetic
        # ≥2 hard signals → synthetic
        # 1 hard signal (just np.random, no keywords, no time axis) →
        # suspicious (could be legitimate randomness in a formula demo)
        result.verdict = "synthetic" if hard_signals >= 2 else "suspicious"

    return result
