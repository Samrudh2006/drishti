# The two code-scanning alerts the analysis cannot see, and why they stay open

Both of these sit on the exact line a fix added, and both stay open on purpose. Neither
is a code fault. Each one is a flow CodeQL still follows because the query does not
recognise the shape that stops it, and the honest options were a note or a piece of code
written to satisfy an analyser. The note won, twice.

**Before trying a model pack on either: models-as-data does not work here.** A data
extension can declare `barrierModel` and `barrierGuardModel` entries, and they are
consulted only by queries whose customization classes read them. Neither of these
queries does. An extension would load, the codeql job would stay green, and the alert
would stay open - green while proving nothing, which is the worst outcome of the three.

## #225 - `py/http-response-splitting` at `evals/voice_repeat/bench.py:267`

The line is `self.send_header("Content-Type", safe_header_value(response.getheader("Content-Type"), "application/json"))`.
`safe_header_value` (same file, line 217) drops everything from the first CR or LF,
filters non-printables and falls back to a fixed type. The value it returns cannot split
a reply.

**What the query recognises.** `HttpHeaderInjectionCustomizations.qll` declares
`abstract class Sanitizer extends DataFlow::Node { }` and implements it exactly once:

```ql
class ReplaceLineBreaksSanitizer extends Sanitizer, DataFlow::CallCfgNode {
  ReplaceLineBreaksSanitizer() {
    this.getFunction().(DataFlow::AttrRead).getAttributeName() = "replace" and
    this.getArg(0).asExpr().(StringLiteral).getText() = "\n"
  }
}
```

A call to `.replace("\n", ...)` with a literal. Nothing else. No class in that file reads
the `barrierModel` extensible, so no model pack can close this alert.

**What would close it honestly.** A query pack that subclasses that `Sanitizer` for
`safe_header_value`. That is real QL, it cannot be validated without the CodeQL CLI, and
it changes what CodeQL runs across the repository rather than how one function is
modelled - not worth it for one alert.

**What was rejected.** Writing the sink as `safe_header_value(...).replace("\n", "")`.
It is a runtime no-op, and it would make the query see the flow as sanitised - but it
would also keep the sink safe if `safe_header_value` ever stopped stripping line breaks,
so a future regression in the function would be quiet. That is the same shape as a test
that passes when its input is missing.

## #221 - `py/polynomial-redos` at `src/drishti/builtin_plan.py:107`

The line is `m_note = _NOTE_RE.match(text.strip())`, reached only after

```python
if len(text) > MAX_RAW_CHARS:  # line 105, MAX_RAW_CHARS = 4_000
    return None
```

so the patterns never see more than 4000 characters, whatever the whitespace.

**What the query recognises.** `PolynomialReDoSCustomizations.qll` has

```ql
class ConstCompareAsSanitizerGuard extends Sanitizer, ConstCompareBarrier { }
```

a comparison with a constant, built in rather than modelled. It covers the branch on
which the comparison holds. This guard returns early, so the regex call sits on the other
branch, and the barrier does not reach it. Again, no `barrierModel` or
`barrierGuardModel` consumption to extend.

**What would close it honestly.** Restructuring the parse so the whole body sits under
`if len(text) <= MAX_RAW_CHARS:`. That satisfies the query, and it is code written for
the analyser, so it was declined on the same grounds as the `.replace` above.

## If either is ever dismissed

That is a decision for the repository's owner, not for the engineer. A dismissal needs a
reason and a name attached to it; nothing here should be read as approving one.
