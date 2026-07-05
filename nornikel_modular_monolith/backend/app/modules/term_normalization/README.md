# Term Normalization Module

`term_normalization` is a standalone real module for normalizing terms, units, synonyms, and Russian-English variants in mining/metallurgy documents.

## What it does

- normalizes domain terms like `Ni`, `никель`, and `nickel`
- normalizes compound names like `SO2`, `SO₂`, and `диоксид серы`
- normalizes units like `мг/л`, `mg/L`, and `mg l-1`
- keeps unknown terms instead of dropping them
- exposes confidence with a readable match reason
- stays self-contained and portable for later integration

## Endpoints

- `GET /api/v1/term_normalization/health`
- `GET /api/v1/term_normalization/status`
- `GET /api/v1/term_normalization/mock`
- `POST /api/v1/term_normalization/run`
- `POST /api/v1/term_normalization/normalize-text`
- `POST /api/v1/term_normalization/normalize-terms`
- `GET /api/v1/term_normalization/dictionaries`
- `GET /api/v1/term_normalization/terms/{term_id}`

## Modes

- `strict` - exact and lemma matches only
- `balanced` - default; exact, lemma, and conservative fuzzy matching
- `fuzzy` - lower threshold for fuzzy fallback

## Dictionaries

The module loads built-in dictionaries from `data/` and can be extended with JSON or YAML files in `TERM_NORMALIZATION_DICTIONARIES_DIR`.

Built-in dictionaries cover NorNickel-style terms such as:

- nickel / `Ni` / `никель`
- copper / `Cu` / `медь`
- sulfur dioxide / `SO2` / `SO₂` / `диоксид серы`
- catholyte / `католит`
- heap leaching / `кучное выщелачивание`
- units such as `mg/L`, `мг/л`, `g/t`, and `ppm`

## Installation

Recommended optional dependencies:

```bash
pip install rapidfuzz pint pymorphy3 pyyaml
```

The module still works with fallbacks if those libraries are unavailable, but matching quality is better when they are installed.

## Examples

Normalize terms:

```json
{
  "terms": ["Ni", "никель", "nickel"],
  "language_hint": "auto",
  "mode": "balanced"
}
```

Normalize text:

```json
{
  "text": "Nickel and copper are tracked in heap leaching operations.",
  "language_hint": "auto",
  "mode": "balanced"
}
```

## Testing

```bash
pytest tests/modules/term_normalization -v
```
