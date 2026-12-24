# B2 — Singlish lexicon: rules alone vs rules + learned aliases

**Measured on synthetic fixtures only.** The corpus is the two long WhatsApp fixtures (`tests/fixtures/whatsapp_long.txt`, `whatsapp_long_rohan.txt`) parsed with `pipeline/parse_whatsapp.py`, plus the invented variant fixture (`tests/fixtures/singlish_variants.txt`). No real chat data is involved.

| | |
|---|---|
| Messages in the corpus | 1012 |
| Distinct words | 68 |
| Alias pairs accepted | 33 |
| Words mapped to a canonical form | 24 |
| Thresholds | PMI >= 2.0, containment >= 0.6, co-occurrence >= 3, edit distance <= 2 |

## The headline number

| Variant sets | Collapsed by the **rules alone** | Collapsed by the **rules + learned aliases** | Collapsed by the rules + aliases + `overrides.csv` |
|---|---|---|---|
| 9 invented sets | **2 of 9** | **6 of 9** | **9 of 9** |

The middle column is the honest measurement of what the corpus taught the miner by itself. The right-hand column adds the hand-written fixes in `singlish/overrides.csv`, which is what ships, but it is a human decision and not a result.

Section B measured the rules-only column at 1 of 9 on its own prototype. The column above is this implementation's own measurement on the same nine sets, so the two numbers are comparable.

## Per set

| Set | Spellings | Distinct keys (rules) | Distinct canonical forms (rules + aliases) | + overrides |
|---|---|---|---|---|
| `aiyo` | `aiyo`, `aiyoo`, `aiyooo` | **1** | **1** | **1** |
| `bn` | `bn`, `bun`, `bung`, `bunn` | **2** | **1** | **1** |
| `ehenam` | `ehenam`, `ehenm`, `ehenama`, `ehem` | **4** | **2** | **1** |
| `hari` | `hari`, `harii`, `hariii`, `harrii` | **1** | **1** | **1** |
| `kawada` | `kawada`, `kewada`, `kawda`, `kwd`, `kawadaa`, `kawatha` | **4** | **3** | **1** |
| `machan` | `machan`, `machang`, `mchn`, `machaan` | **2** | **1** | **1** |
| `mokada` | `mokada`, `mokadha`, `mkd`, `mokadaa` | **2** | **2** | **1** |
| `nangi` | `nangi`, `nangee`, `nange`, `ngi` | **3** | **1** | **1** |
| `oyata` | `oyata`, `oyaata`, `oyta`, `oyath` | **3** | **1** | **1** |

## The accepted alias pairs

| Word A | Word B | Messages holding both | PMI | Containment | Edit distance |
|---|---|---|---|---|---|
| `aiyo` | `aiyoo` | 8 | 4.43 | 1.00 | 1 |
| `aiyo` | `aiyooo` | 8 | 4.43 | 1.00 | 2 |
| `bn` | `bun` | 6 | 4.43 | 1.00 | 1 |
| `bn` | `bung` | 6 | 4.43 | 1.00 | 2 |
| `bn` | `bunn` | 6 | 4.43 | 1.00 | 2 |
| `ehenam` | `ehenama` | 6 | 4.43 | 1.00 | 1 |
| `ehenam` | `ehenm` | 6 | 4.43 | 1.00 | 1 |
| `hari` | `harii` | 6 | 4.43 | 1.00 | 1 |
| `hari` | `hariii` | 6 | 4.43 | 1.00 | 2 |
| `hari` | `harrii` | 6 | 4.43 | 1.00 | 2 |
| `mokada` | `mokadaa` | 6 | 4.43 | 1.00 | 1 |
| `mokada` | `mokadha` | 6 | 4.43 | 1.00 | 1 |
| `nange` | `nangi` | 6 | 4.43 | 1.00 | 1 |
| `nangee` | `nangi` | 6 | 4.43 | 1.00 | 2 |
| `nangi` | `ngi` | 6 | 4.43 | 1.00 | 2 |
| `oyaata` | `oyata` | 6 | 4.43 | 1.00 | 1 |
| `oyata` | `oyath` | 6 | 4.43 | 1.00 | 1 |
| `oyata` | `oyta` | 6 | 4.43 | 1.00 | 1 |
| `kawada` | `kawadaa` | 4 | 4.43 | 1.00 | 1 |
| `kawada` | `kawda` | 4 | 4.43 | 1.00 | 1 |
| `kawada` | `kewada` | 4 | 4.43 | 1.00 | 1 |
| `bun` | `bung` | 3 | 4.43 | 0.50 | 1 |
| `bung` | `bunn` | 3 | 4.43 | 0.50 | 1 |
| `ehenama` | `ehenm` | 3 | 4.43 | 0.50 | 2 |
| `harii` | `hariii` | 3 | 4.43 | 0.50 | 1 |
| `hariii` | `harrii` | 3 | 4.43 | 0.50 | 1 |
| `nange` | `nangee` | 3 | 4.43 | 0.50 | 1 |
| `oyaata` | `oyta` | 3 | 4.43 | 0.50 | 2 |
| `oyath` | `oyta` | 3 | 4.43 | 0.50 | 2 |
| `aiyoo` | `aiyooo` | 4 | 4.15 | 0.50 | 1 |
| `machaan` | `machan` | 6 | 1.21 | 1.00 | 1 |
| `machan` | `machang` | 6 | 1.21 | 1.00 | 1 |
| `machan` | `mchn` | 6 | 1.21 | 1.00 | 2 |

## The pairs that were refused

None: every candidate pair the rules nominated was accepted.

## The hard guard list

These words are never merged, whatever the corpus says. The list holds the subjects' and correspondents' names (read from `pipeline/subjects.json`), the English lookalikes and the ambiguous Sinhala homographs.

`+94771234567`, `0771234567`, `0773344556`, `0775566778`, `0779988776`, `94771234567`, `all`, `an`, `any`, `api`, `are`, `at`, `bad`, `bat`, `be`, `been`, `but`, `cab`, `can`, `chamara dissanayake`, `da`, `dad`, `day`, `did`, `do`, `does`, `for`, `from`, `had`, `has`, `he`, `i`, `if`, `in`, `it`, `kamani`, `kamani silva`, `ki`, `mad`, `man`, `map`, `mata`, `may`, `me`, `my`, `ne`, `new`, `no`, `not`, `now`, `nuwan`, `nuwan p.`, `nuwan perera`, `of`, `old`, `on`, `one`, `or`, `out`, `pal`, `path`, `rohan fernando`, `sand`, `she`, `sir`, `so`, `sum`, `to`, `up`, `us`, `was`, `way`, `we`, `were`, `will`, `you`

## Honest limits

- The corpus is synthetic and small. The numbers here show the algorithm works on a corpus where the variants really do co-occur; on the owner's real chats the thresholds will need re-tuning (Section B §5g says the same).
- The `machan` family is the reason both measures are used. PMI alone rejects it, because "machan" is very frequent in the fixture and the PMI is dragged below the threshold; the containment score accepts it, because every "machang" in the fixture sits next to a "machan".
- `overrides.csv` is applied *after* the mining and wins over it. That is why the alias table is reproducible: re-running the miner on the same corpus gives the same table.
- The Swa-Bhasha dataset was **not used**. See `singlish/README.md` for why.
