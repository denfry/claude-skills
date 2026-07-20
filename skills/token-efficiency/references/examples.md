# Worked examples

Concrete before/after transformations for each principle in `SKILL.md`. These are
illustrations, not templates to copy verbatim — the point is the *pattern*, not the
wording.

## Reasoning (thinking blocks)

**Task:** "Is 133 prime?"

Bloated reasoning:
> Let me think about this carefully. First, I'll recall what a prime number is: a
> number greater than 1 with no positive divisors other than 1 and itself. Now let me
> check 133. Is it divisible by 2? No, it's odd. Is it divisible by 3? 1+3+3=7, not
> divisible by 3. Is it divisible by 5? Doesn't end in 0 or 5, so no. Is it divisible
> by 7? 133/7 = 19. So 133 = 7 × 19. Let me double check: 7 × 19 = 7×20 - 7 = 140-7 =
> 133. Yes that's correct. So 133 is not prime. Let me also verify by checking 11:
> 133/11 = 12.09, not a whole number, consistent with what we found. So the final
> answer is that 133 is not prime, since it factors as 7 × 19.

Efficient reasoning:
> 133 = 7 × 19 (7×19=133 ✓.) Not prime.

The efficient version checks divisibility by the one factor that resolves it,
confirms with a single multiplication, and stops. It doesn't re-verify with a second
divisor once the answer is certain, and it doesn't narrate the definition of "prime"
back to itself.

## Prose responses

**Task:** "Does this repo use Poetry or pip?"

Bloated:
> Great question! Let's take a look at the repository to figure this out. Dependency
> management is an important part of any Python project, and there are several tools
> commonly used, including pip with requirements.txt, Poetry with pyproject.toml, and
> others like PDM or Hatch. In order to determine which one this project uses, I
> checked the root directory for the relevant marker files. I found a `pyproject.toml`
> file with a `[tool.poetry]` section, which indicates that this project uses Poetry
> for dependency management rather than plain pip with a requirements.txt file. I hope
> this helps! Let me know if you have any other questions about the project setup.

Efficient:
> Poetry — `pyproject.toml` has a `[tool.poetry]` section.

The efficient version leads with the answer, gives exactly the one piece of evidence
needed to trust it, and skips the tour of alternative tools the user didn't ask about.

## Code changes

**Task:** "Change the default timeout to 30s in `parse_config`."

Bloated response: pastes the entire `config.py` file back with one line changed, then
re-explains what the whole file does underneath it.

Efficient response: a single targeted edit —

```diff
- DEFAULT_TIMEOUT = 10
+ DEFAULT_TIMEOUT = 30
```

with one line of prose: "Bumped `DEFAULT_TIMEOUT` in `parse_config` (config.py:14) to
30." No restatement of the surrounding function, no re-paste of unrelated code.

## Common filler to cut

| Filler | Why it adds nothing |
|---|---|
| "It's worth noting that..." | The note is either worth including (say it directly) or not (cut it). |
| "In order to..." | Almost always shortens to "to". |
| "As mentioned previously..." | Either the reader remembers, or repeat the fact plainly without the pointer. |
| "I hope this helps!" | Closing filler with no information. |
| "Please let me know if you have any questions." | Implicit in every conversational turn; doesn't need restating. |
| "Let's dive into..." / "Let's take a look at..." | Announces an action instead of doing it. |
| "Certainly! I'd be happy to help with that." | Restates agreement to do the thing you're about to do anyway. |

## Where NOT to apply this (guardrail examples)

- User: "Will this migration lock the table?" — even if the answer is "no", keep the
  one-sentence caveat about the specific condition under which it *would* lock. That
  caveat is safety-relevant, not filler.
- User: "Set up auth for this endpoint" with no framework specified — one clarifying
  question here (which auth scheme, or which framework) is cheaper than guessing
  wrong and redoing the work.
- User: "Give me a thorough security review of this diff" — this is an explicit
  request for depth; don't apply brevity defaults against it.
