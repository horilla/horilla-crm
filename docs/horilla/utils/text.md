# Horilla text utilities (`horilla.utils.text`)

## Purpose

`horilla/utils/text.py` is a thin wrapper around Django’s `django.utils.text` helpers, plus a few Horilla helpers that no Django module provides (`value_key`, `title_words`, `select_placeholder`, `enter_placeholder`, `select_placeholder_lazy`).

It exists so app code can keep one standard import path:

- instead of `from django.utils.text import slugify, …`
- use `from horilla.utils.text import slugify, …`

This matches the pattern used by `horilla.utils.translation`, `horilla.utils.timezone`, and `horilla.utils.html`.

---

## Module layout

```text
horilla/utils/
└── text.py   # re-exports django.utils.text functions + Horilla text helpers
```

This page is `docs/horilla/utils/text.md`.

---

## What it re-exports

`horilla.utils.text` re-exports these names from `django.utils.text`:

- `Truncator`
- `camel_case_to_spaces`
- `capfirst`
- `compress_sequence`
- `compress_string`
- `get_text_list`
- `get_valid_filename`
- `normalize_newlines`
- `phone2numeric`
- `slugify`
- `smart_split`
- `unescape_string_literal`
- `wrap`

---

## Horilla helpers defined here

All are in `__all__`, so `from horilla.utils.text import value_key` works.

### `value_key(value)` (v1.20.0, `b783b1e8e`)

```python
def value_key(value):
    normalized = " ".join(str(value).split()).casefold()
    return hashlib.sha1(normalized.encode("utf-8")).hexdigest()[:16]
```

A stable, script-independent key for a text value, used by the data import to key file values in its value mappings (`fk_mappings`, `choice_mappings`) and by the `import_key` template filter (`generics/templatetags/horilla_tags/field_filters.py`).

| Property | Detail |
|----------|--------|
| Case and spacing | Whitespace is collapsed and the text is case-folded first, so `"John  Mathew"` and `"john mathew"` give the same key |
| Any script | `slugify` removes characters outside ASCII letters, digits, `-` and `_` (unless `allow_unicode`), so values written in Malayalam, Arabic or Chinese collapse into the same slug (often empty). The SHA-1 of the UTF-8 text keeps them apart |
| Numbers | `1.0` and `10` give different keys (`slugify("1.0")` is `"10"`) |
| Shape | 16 hexadecimal characters, safe in an HTML `name` or `id` attribute such as `choice_mapping_<field>_<key>` |
| Not for security | SHA-1 is used only to get a short key; do not use it for secrets or integrity checks |

```python
from horilla.utils.text import value_key

value_key("John  Mathew") == value_key("john mathew")   # True
value_key("1.0") == value_key("10")                      # False
```

### Placeholders and titles

| Function | Result |
|----------|--------|
| `title_words(value)` | Upper-cases the first letter of every space separated word and leaves the rest as written |
| `select_placeholder(label)` | `"Select <Label>"` for a dropdown; each word is capitalised except small words after the first (`a`, `an`, `the`, `of`, `to`, `in`, `on`, `for`, `and`, `or`, `at`, `by`, `as`), and the verb is translated with `gettext` |
| `enter_placeholder(label)` | The same for a text input: `"Enter <Label>"` |
| `select_placeholder_lazy` | `lazy(select_placeholder, str)` for use in class bodies and form definitions |

---

## Common usage

```python
from horilla.utils.text import slugify, Truncator, capfirst

name = slugify("My Report Title")  # "my-report-title"
```

Used across import/export, upload path generation, charts, and group-by views.

---

## Coding rule

If Horilla re-exports the symbol, import from `horilla.utils.text` — not `django.utils.text`.

See [coding_rule.md](../../coding_rule.md) and the package overview in [utils.md](./utils.md).
