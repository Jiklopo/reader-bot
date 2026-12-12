# Links: spec

Implementation and testing decisions, out of scope and notes: [design.md](design.md).

## Problem Statement

The reader finds articles and Telegram posts throughout the day but has no time to read them on the spot. Browser tabs, "Saved Messages" and bookmarks pile up without context: there is no way to see what a link is about, no order, no notion of "done", and posts from private channels are hard to find again. The reader wants one place to drop things into from Telegram and a calm way to work through them later.

## Solution

A personal Telegram bot. The reader sends it a link or forwards a post; the bot immediately acknowledges, then in the background downloads the page, extracts the article text and title, writes a 1–3 sentence summary in the article's language with Anthropic Haiku, and stores everything in SQLite. Later the reader opens a single live "card" message (`/next`, `/random`, `/list`) and works through the queue with buttons: next, read, delete, and read inside Telegram through a lazily created Telegraph page with Instant View. Duplicates are detected per source and re-queued instead of stored twice.

## User Stories

### Saving links
1. As a reader, I want to send a URL to the bot, so that the article is saved for later.
2. As a reader, I want a message with a link among other text (e.g. a Habr app share "Title https://habr.com/…") saved by its first http(s) link, so that one message is one article and the rest is ignored.
3. As a reader, I want a message with no link that is not a forward answered with "Пришли ссылку или перешли пост" and nothing saved, so that I know what the bot expects.
4. As a reader, I want an instant "⏳ Сохраняю…" reply, so that I know the bot received the link before processing finishes.
5. As a reader, I want that same message edited to "✅ <title>" when processing succeeds, so that the chat stays clean and I see what was saved.
6. As a reader, I want the bot to extract the main text and title from the page, so that I can read without ads and navigation.
7. As a reader, I want the full article text stored, so that I can read it later even if the page changes or disappears.
8. As a reader, I want links that differ only by `utm_*` parameters or a `#fragment` treated as the same article, so that tracking noise does not create duplicates.
9. As a reader, I want a link already in my unread queue to answer "↩️ Уже в очереди", so that I do not get duplicates.
10. As a reader, I want a link I already read or deleted to return to the queue with "↩️ Возвращено в очередь", so that re-sending means "I want this again".
11. As a reader, I want a restored article to go to the end of the queue, so that it follows FIFO like a new save.
12. As a reader, I want a page that cannot be downloaded, parsed or summarized saved anyway with "⚠️ <url> сохранён без саммари", so that I never lose a link.
13. As a reader, I want a "🔄 Повторить" button on that warning, so that I can retry when the site is back.
14. As a reader, I want a retry that succeeds to edit the warning into "✅ <title>", so that the outcome is visible in place.
15. As a reader, I want articles that were still processing when the bot restarted to finish automatically and edit their original "⏳ Сохраняю…" message, so that a deploy never loses work or leaves a stale reply.
16. As a reader, I want the bot to stay responsive while pages download, so that I can keep sending links.

### Forwarded Telegram posts
17. As a reader, I want a forwarded post saved as the post itself with links inside its text ignored, so that one forward is one article.
18. As a reader, I want to forward a post from a public channel and have it saved as `t.me/<username>/<id>`, so that the card links to the original post.
19. As a reader, I want a post from a private channel saved as `t.me/c/<chat_id without -100>/<msg_id>`, so that I can open it if I am a member.
20. As a reader, I want a forward from a user, a hidden user or a group saved without a link, so that the text is still kept.
21. As a reader, I want posts without a link deduplicated by their text, so that forwarding the same text twice does not create two entries.
22. As a reader, I want posts with a link deduplicated by chat and message id, so that the same post forwarded twice is detected.
23. As a reader, I want the first line of a post used as its title, so that the list is readable.
24. As a reader, I want short posts (under ~80 words) stored without a summary and shown in full on the card, so that I do not pay for summarizing a few lines.
25. As a reader, I want longer posts summarized like articles, so that the card tells me what the post is about.
26. As a reader, I want the caption of a photo or video post treated as the post text, so that media posts are saved too; the media itself is not stored.

### Summaries
27. As a reader, I want summaries in the article's own language, so that Russian articles get Russian summaries and English ones English.
28. As a reader, I want summaries of 1–3 terse sentences without intros like "В статье рассказывается", so that I decide quickly whether to read.
29. As a reader, I want long articles summarized from their beginning and end, so that conclusions are covered without sending the whole text.

### Reading the queue
30. As a reader, I want `/next` to show the oldest unread article, so that I work through the queue in order.
31. As a reader, I want `/random` to show a random unread article, so that I can pick something by mood.
32. As a reader, I want `/list` to show 10 unread titles per page as buttons truncated to ~40 characters, so that I can choose what to read.
33. As a reader, I want "◀️" and "▶️" buttons on the list, so that I can page through a long queue.
34. As a reader, I want tapping a list item to open its card, so that I can read the chosen article.
35. As a reader, I want "Следующая" on a card opened from the list to continue from that article, so that I keep my place.
36. As a reader, I want the card to show title, summary and link, so that I have everything in one message.
37. As a reader, I want every action to edit the same card message, so that the chat does not fill with old cards.
38. As a reader, I want "Следующая" to show the next unread article by save time, so that I can skip without changing state.
39. As a reader, I want "🎲 Ещё случайная" instead of "Следующая" in random mode, so that I keep getting random picks.
40. As a reader, I want "Прочитано" to mark the article read and show the next one, so that I move on in one tap.
41. As a reader, I want "Удалить" to remove the article from the queue and show the next one, so that I can drop things I no longer want.
42. As a reader, I want deleted articles kept in the database, so that re-sending the link restores them.
43. As a reader, I want "🎉 Всё прочитано" when nothing is unread, so that I know I am done.
44. As a reader, I want the end of the queue after "Следующая" to show "🎉 Всё прочитано" too, so that the card never shows a stale article.
45. As a reader, I want a failed article's card to show the link and "🔄 Повторить", so that I can retry from the queue.
46. As a reader, I want a card for a short post to show the post text instead of a summary, so that I can read it right on the card.
47. As a reader, I want `/next`, `/random` and `/list` to include articles still processing, with "⏳ саммари готовится" in place of the summary, so that nothing is skipped.
48. As a reader, I want every button tap acknowledged, so that Telegram does not show a spinning button.
49. As a reader, I want a button on an outdated card to do no harm and re-render the card to the current next article with an "Уже обновлено" toast, so that old cards never act twice.

### Reading inside Telegram
50. As a reader, I want a "📖 Читать" button for emails and posts without a link, so that I can read the stored text in Instant View.
51. As a reader, I want web articles to keep their original link, so that I read them on the source site.
52. As a reader, I want the Telegraph page created only when I first press "📖 Читать", so that pages exist only for what I actually read.
53. As a reader, I want the same Telegraph page reused on later taps, so that the bot does not create duplicates.
54. As a reader, I want a Telegraph error on "📖 Читать" shown as the toast "Не удалось создать страницу, попробуй позже" with the card unchanged, so that I can try again later.
55. As a reader, I want Telegraph pages to have unguessable URLs and a neutral author, so that my reading list is not discoverable or tied to my name.

### Access and operation
56. As a reader, I want only whitelisted Telegram accounts to be served, so that strangers cannot use my bot or my LLM budget.
57. As a reader, I want messages from unknown users ignored silently, so that the bot does not reveal itself.
58. As a reader, I want each user to see only their own articles, so that data never mixes if a second user is added.
59. As an operator, I want to add a user with `user add --telegram-id --email`, so that I control the whitelist from the server.
60. As an operator, I want `user list` and `user remove`, so that I can audit and revoke access.
61. As an operator, I want the Telegraph account token created once and kept in `.env`, so that it never lands in the repo.
62. As an operator, I want webhook requests without the right secret rejected, so that nobody can inject fake updates.
63. As an operator, I want the bot to run locally in polling mode with a dev bot, so that I can test without touching production.
64. As an operator, I want live tests against Anthropic, Telegraph and a real article site to be opt-in, so that `make test` stays fast and free.
