# Shuiyuan Community Reading Plan

## Goal

Produce a reading-only guide for agents connected to `shuiyuan`, helping them understand Shuiyuan community context when reading, summarizing, searching, or referencing public forum content.

This guide should explain Shuiyuan-specific abbreviations, custom emoji and sticker-like emoji usage, slogans, fixed phrases, and topic-type conventions. It must focus on comprehension only. It must not teach agents how to imitate Shuiyuan users, post, reply, persuade, or participate socially.

Custom emoji are a first-class target of this work. On Shuiyuan, emoji often carry community-specific meanings that are not obvious from the image, emoji name, or ordinary internet usage. Agents should treat them as semantic context, not decoration.

## Scope

The output document should help agents answer questions such as:

- What does this abbreviation likely mean in Shuiyuan context?
- What does this custom emoji mean in Shuiyuan context, beyond its literal image or short name?
- Is this emoji or meme literal, joking, ironic, self-deprecating, affectionate, sarcastic, dismissive, or used as an in-group signal?
- Is a phrase a common slogan, local joke, topic-specific habit, or ordinary language?
- What topic type is this, and what reading assumptions are appropriate?
- What should an agent preserve verbatim because the meaning is context-dependent?
- What should an agent avoid over-interpreting?


## Sampling Plan

Read a diverse set of public Shuiyuan topics instead of relying on one high-activity thread.

Recommended topic categories:

- Water threads and diary threads: daily tone, familiar interactions, repeated emoji, fixed jokes.
- Freshman, course selection, and academic topics: school-specific abbreviations, course names, campus terminology.
- Treehole, relationship, and life topics: privacy-sensitive context, emotional tone, joking boundaries.
- Technical, tool, and tutorial topics: more formal discussion style and terminology.
- Moderation, rules, and campus feedback topics: rule-related phrasing, admin/moderation context.
- Recent popular topics: currently active usage and high-frequency community language.

For emoji specifically, sample both high-frequency emoji and confusing low-frequency emoji. Do not only collect emoji that are easy to infer. Prioritize emoji whose Shuiyuan meaning differs from literal image meaning, emoji that modify the tone of nearby text, and emoji that appear as a reply by themselves.

The goal is not exhaustive coverage. Prioritize terms, emoji, and patterns that are frequent, easy to misunderstand, or important for accurate summaries.

## Record Format

For each useful term, emoji, meme, or fixed phrase, record:

- Original form: the abbreviation, emoji name, meme text, or phrase.
- Likely meaning: reading-comprehension explanation only.
- Common tone: serious, joking, ironic, self-deprecating, affectionate, sarcastic, etc.
- Usage context: topic types or situations where it appears.
- Misreading risk: how an agent might misunderstand it.
- Confidence: high, medium, or low.
- Evidence: cite `topic_id`, `post_id`, and `post_number` where possible.

For custom emoji, additionally record:

- Emoji token/name as seen in raw text, for example `:emoji_name:`.
- Literal visual meaning if visible or inferable.
- Shuiyuan-specific pragmatic meaning.
- Whether it usually softens, intensifies, reverses, mocks, agrees with, or distances the surrounding text.
- Whether it can stand alone as a complete response.
- Whether the meaning depends on the author, topic type, or preceding reply chain.
- Common co-occurring words, slogans, or other emoji.
- Whether the emoji should usually be preserved verbatim in summaries because translation would lose nuance.

Do not describe a URL suffix such as `/917` as "917th floor". In Discourse/Shuiyuan links, treat it as `post_number`. When needed, write: `topic_id=467752, post_number=917, post_id=...`.

## Uncertainty Handling

Ask the user for confirmation before adding an interpretation when:

- An abbreviation has multiple plausible meanings and context does not disambiguate it.
- An emoji clearly has a non-literal or community-specific meaning but its tone is uncertain.
- An emoji appears frequently but its meaning cannot be inferred from surrounding text.
- An emoji appears alone as a reply and the response function is unclear.
- An emoji seems to reverse or soften the literal meaning of nearby text.
- The same emoji appears to have different meanings in different topic types.
- A phrase may be a local, temporary, or small-circle joke rather than a site-wide convention.
- The meaning depends on Shuiyuan history, old events, specific community figures, or old memes.
- The text may be ironic, sarcastic, or double-layered, but the direction is unclear.
- The explanation involves identity labels, departments, groups, or sensitive social categories.

Ask concise questions with competing interpretations, for example:

```text
I saw "xxx" in several posts. It may mean A or B. In Shuiyuan context, which is more likely?
```

For emoji, ask with the token and a compact context summary, for example:

```text
I saw `:xxx:` used after self-deprecating comments and also as a standalone reply. Does it usually mean A, B, or something Shuiyuan-specific?
```

Do not ask the user to re-analyze large blocks of text. Provide the minimal necessary context and the specific uncertainty.

## Final Document

Recommended output path:

`skills/shuiyuan/references/community-reading.md`

Recommended structure:

```markdown
# Shuiyuan Community Reading Guide for Agents

## Scope
## General Reading Principles
## Common Abbreviations
## Common Emoji and Meme Usage
## Emoji Interpretation Rules
## Common Slogans and Fixed Phrases
## Topic-Type Reading Notes
## Ambiguous or Context-Dependent Terms
## Citation and Post Reference Rules
## What Agents Should Avoid
## Maintenance Notes
```

## Agent Behavior Principles

Agents using the final guide should:

- Preserve Shuiyuan-specific terms when translating them would lose nuance.
- Mark uncertain interpretations as tentative.
- Avoid treating jokes, memes, and self-deprecation as literal factual claims.
- Treat custom emoji as meaningful discourse markers, not decorative punctuation.
- Preserve unclear custom emoji tokens instead of replacing them with guessed English or Chinese descriptions.
- Avoid imitating aggressive, sarcastic, or highly local phrasing.
- Avoid broad claims based on one user's wording.
- Be especially conservative around treehole, relationship, mental-health, identity, and conflict topics.

## Maintenance

Community language changes. The guide should include confidence levels and should be updated when repeated new evidence appears across multiple topics. Emoji meanings should be revisited more frequently than ordinary abbreviations because they can shift through repeated ironic or in-group usage.
