# Multilingual publishing

The platform supports **at most 10 locales**, starting with two. The unit of
work is **one project per locale**: research, prompts, publishing, internal
links and Search Console ingestion already filter by project, so no schema-wide
locale dimension is needed. `project_settings.multilingual` holds the stack
(`none` / `polylang`), the default Polylang code and the locale→code map.

## WordPress: Polylang free

Polylang is the smallest stack that provides `?lang=` on create and automatic
hreflang; the site does not need a paid multilingual plugin. Its free REST API
cannot create a translation group, so install the bundled mu-plugin:

```
wp-content/mu-plugins/ezdistro-translations.php
```

It adds `POST /wp-json/ezdistro/v1/translations` with `{post_id, lang,
translation_of}`, authenticates with the same WordPress application password the
publisher uses, checks `edit_post` on both posts and calls
`pll_save_post_translations()`. Point the source article's
`translationOf`/`wpLang` fields at the original; publishing links the group and
then reads the public page back for `<link rel="alternate" hreflang>`. A missing
alternate is flagged, never assumed.

## Content strategy

- **Do not translate 500 pages into 10 languages.** That is scaled content that
  adds nothing, which is exactly what Google's policy targets.
- **Pick locales from evidence:** Search Console country impressions, existing
  referral traffic and business relevance. Start with two.
- **Research per locale** with the existing research run (`country`, `language`,
  `locale`). English demand is not a proxy for local demand.
- **Transcreate, not translate,** the top 20–30 pages per locale: local
  examples, local intent and local terminology. Measure for 90 days before
  expanding.
- **Internal links stay within a locale.** Hreflang handles cross-language
  discovery; do not build a cross-language link mesh.
- **Search Console stays one property per domain.** Filter by page prefix per
  locale and compare cohorts of the same page type and age, not the site average.
  Seasonality and algorithm updates confound small samples; say so.
