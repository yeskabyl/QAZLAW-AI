# Source audit: adilet.zan.kz

What the main legal source really returns, and what our code must do about it. Checked on 22–23 December 2026, and once more on 31 December, with a small number of requests, about one per second, on paths that `robots.txt` allows. Statements about the law are my reading of the published Russian texts and need a lawyer's confirmation.

## Is it the right source?

Adilet is the most practical source: it has about 900,000 acts, with Kazakh and Russian texts, past editions and structured data. It is not the final authority, though. Article 37 of the Law "On Legal Acts" (`Z1600000480`, edition of 14 July 2026) lists the official publications, among them the electronic Reference Control Bank of legal acts. It says that these must be used when the law is applied. Adilet is not named anywhere in that law.

So Adilet is our working source, and every report tells the user to confirm the wording in an official publication. Comparing our copy with the Reference Control Bank is a later step. I have not looked at how to access it.

**Terms of use**

- `robots.txt` allows `/api/documents/by-ngr/`, `/api/documents/{id}` and `/api/documents/*/versions`. It forbids site search and several other API paths. Crawlers that collect AI training data are blocked completely; agents that fetch a page for a user's question are not.
- The user agreement says that texts of acts are not protected by copyright, but the database is. Research and professional use is allowed if the source is named. Bots that cause excessive load and unauthorised commercial use of the database are not.
- What follows: the importer uses only the allowed paths, waits at least one second between requests and names the source with every citation. Ask `support@zqai.kz` before any commercial launch.

## What the data looks like, and the rule we follow

| What we saw | Rule |
|---|---|
| Act pages are an empty shell. The text comes from a JSON API as HTML. | Read the API. Never scrape pages. |
| Status codes `new`, `upd` and `err` all mean "in force". `err` is not an error: the Constitution of 2026 and the Tax Code of 2025 both have it. `yts` means repealed, `stp` terminated. | Map known codes only. A new code becomes "unknown", not "in force". |
| The field `is_actual` is true even for the repealed Constitution of 1995. | Never use it. |
| Dates are midnight at UTC+6, even for 2026, although Kazakhstan moved to UTC+5 in 2024. | Convert with a fixed UTC+6. A normal time zone conversion gives the day before. |
| `adoption_date` can be empty or wrong. For the Civil Code it says 1 March 1995, while the official name says 27 December 1994. | Take the adoption date from the official name. |
| There is no field for the date when an act started to apply. The act's last articles say it. | Read it from the text and check it by hand (see below). |
| `title_ru` holds the title in the language of the record, Kazakh included. `title_kz` sometimes holds Russian text. | Use `title_ru` for both languages. |
| The list of editions is paged. One request can return up to 500 entries. | Ask for 500 and compare with the total that the answer states. |
| The list contains working copies with the status `bak` or `del`. One spelling of `bak` has a Cyrillic "а". The site itself hides them. | Leave them out. |
| `publication_reference` lists where and when a law was printed, usually two newspapers and the electronic publication. | The earliest date is the first official publication. |
| Some words contain Latin letters that look like Cyrillic ones, for example "c 01.05.2026" or the "i" in old Kazakh texts. | Letters that look the same count as equal when a quote is compared. |
| The server does not send the certificate of its issuer. Browsers fetch it themselves. OpenSSL, and so Python on Linux, refuses the connection. | Fetch the missing certificate from the address that the server's certificate names, then verify the complete chain against the usual roots. |
| Headings use four different HTML patterns. My first parser found 0 of 31 articles in the AI Law. | Account for every article number (see below). |
| Sections and chapters are marked as headings, but four chapter titles are ordinary paragraphs. One is chapter 18 of the Labour Code, on safety at work. | Account for every chapter number too. Otherwise the articles of chapter 18 would silently land in chapter 17. |
| English texts are marked "Unofficial translation". They have no article anchors, and the Labour Code has two articles numbered 143. | English is never quoted as law. |
| Links such as `adilet.zan.kz/rus/docs/K1500000414#z139` open at the right article in Chrome, in Russian and Kazakh. The anchor is not always the article number: Civil Code art. 383 is `#z808`. | Store the anchor with each article. |

### One date can have two different texts

The Labour Code (`K1500000414`) has 102 records but only 89 different edition dates. Six dates are shared by two to six records. I compared all of them article by article:

- On four dates the records are identical.
- On 13 August 2026 one editorial notice differs.
- On 6 September 2026 the wording of arts. 26, 52, 53, 69 and 127-3 differs. These include who may not be hired and when an employee can be dismissed. In art. 127-3 the older record prints as current law a rule that, according to the newer record, starts on 1 January 2027.

The newer September record was last updated on 4 December 2026, so the source corrects published text without changing its date. The version list shows no sign of this. Once the next edition appears, probably on 1 January 2027, it may no longer show which of the six records is right.

**Rule:** a text is identified by act, language, date **and a hash of its content**. The record marked current wins. If none is marked, the importer compares them, and an article whose wording differs is never shown as confirmed.

### When an edition starts to apply

Under art. 42 of the Law "On Legal Acts" a law enters into force when it is signed, but it usually starts to apply ten days after publication or on a date it names. The source follows this. The Labour Code edition of 3 June 2026 changed no article's working text and only added notices about coming changes. The changes themselves appear in the later editions I compared: 26 articles by 8 June, 46 by 4 August, 14 by 25 August and 8 by 6 September.

A new act can also wait months before it applies. The edition of the current Constitution is dated 15 March 2026, but it applied only from 1 July. Before that, the Constitution of 1995 was still in force.

**Rule:** the text for a date is the latest edition dated on or before it, provided the act itself had started to apply. If that start date is not established, the article is "unconfirmed". In this project "in force" means "applies", not "signed".

*Measured* on all 377 editions that we import, with the Russian texts of thirteen acts. Between two editions that follow each other, 504 articles changed. The footnote of a changed article usually names the law and says when it takes effect. For each article I compared that day with the date of the edition:

| The changed article | Articles |
|---|---|
| The law takes effect exactly on the date of the edition. Seen in twelve acts. | 236 |
| The article has no new footnote. Most of these changes replaced a word in the whole act, and only the note at the top of the act mentions them. | 206 |
| The law takes effect **later** than the date of the edition | 54 |
| The law applies to the time before it was signed (Law 172-VIII of 15 March 2025, from 1 January 2025) | 5 |
| Only an old footnote was corrected, or the law's number is misspelled | 3 |

So the rule holds, with one important exception. **Laws that start ten days after their publication are printed at once**, in an edition dated with the day on which the law was signed. That explains 45 of the 54 early articles. If a law starts later than that, the source waits for the start and only announces the change. Eight others are early by a week or less, because the law's record does not name its first publication. The last one is the rule in Labour Code art. 127-3 that starts on 1 January 2027 (see above).

**Rule for new wordings:** if a footnote names a law that was adopted less than 45 days before the edition, the importer works out the first day on which it applies. It takes the date in the footnote, or the law's first publication plus the period. Until that day the article is "unconfirmed" and the user sees why. If the publication date is not known yet, the article stays "unconfirmed", and the importer asks again the next day.

Two details of the calculation:

- The day of publication is not counted. A law published on 10 July that starts after ten days applies from 21 July.
- The source counts months from the day after publication. Three laws with a known start confirm this (256-VIII, 213-VIII and 138-VIII), so we count in the same way.

**Known gap:** a law that applies to the past is not projected back. A question about February 2025 gets the wording that was published at that time.

### Notices inside the text

The Russian texts of the acts below contain 78 notices from the publisher. Only 22 of them announce a change on a plain date. The others include:

- provisions that start to apply only after another law does (Entrepreneurial Code, for example art. 22);
- provisions suspended for three years with a temporary wording (Labour Code arts. 26, 52, 53);
- wording that applies only to towns and villages with more than 2,000 people (Civil Code, General Part);
- a provision under review by the Constitutional Court (Labour Code art. 26).

Fourteen are about the Constitutional Court. Four of its rulings found the text constitutional as it is printed, and those take nothing away from the article. Some of these remarks are printed in red without the word "Note", so the parser cannot rely on that word.

I read all Russian notices one by one and compared the result of the classification. A few conditions are printed in only one of the two languages. Since both texts are the same law, a condition from one language counts for both.

**Rule:** only a notice that announces a change to the printed text on a stated date is turned into a date. Every other notice makes the article "unconfirmed", and the user sees the notice itself.

### Every article number is accounted for

A missed article is a silent error, so every number from 1 to the last one must be either present or explained by a note. The prototype found one real mistake this way: Civil Code art. 147, the definition of a transaction, had run together with a chapter title.

*Measured* with the importer's parser on the 26 current texts and on 351 past editions of the Civil and Labour Codes and the other acts: no number is missing without an explanation. In the current Russian texts 181 numbers are missing on purpose, and each has a note that says why. The Russian and the Kazakh text of every act contain exactly the same article numbers.

The check cannot see a missing inserted article (such as 146-5) or a missing end of the act. For those, the importer compares the list of articles with the other language and with the previous edition. It refuses an act with an unexplained gap or loss.

**The numbered paragraphs inside an article are counted too.** At first they were not, and that hid a mistake of ours until Phase 9: the parser took the ordinary words "за исключением" ("except") for a note that something had been removed ("исключен"), and dropped the paragraph. Eleven paragraphs of the Russian texts were missing, for example in Civil Code arts. 154, 282 and 1052 and in Housing Law art. 107. They were found by comparing the numbers in the two official texts. Now a gap in the numbers of an article needs a note that explains it, or the edition is refused.

What the parser had to learn, so that nobody removes it by mistake:

- An article can end by itself. The note then says "действовала до …" ("applied until …") and not "исключена" ("removed").
- The Kazakh Civil Code prints the bare number "810-812." where articles were removed. The Kazakh Civil Procedure Code writes "133-1 бап" without the hyphen.
- "За исключением" is not a note about a removed paragraph, and "алып тасталды" is one in several spellings, for example "алып тапсталды".
- The Housing Law prints the heading of chapter 7 twice.
- Some headings hold two at once: "Глава 13 … Параграф 1 …".

### Mistakes in the source itself

- **Labour Code art. 178** forbids dismissing people because of a strike, with one exception. The Russian text finds the exception in art. 52, the Kazakh text in art. 51, in all 39 editions that we have. Both texts are official, so we cannot decide which one is right.
- **Housing Law art. 22**, Russian, edition of 14 September 2026: the letters "пользоваться ж" stand in the wrong place, so one sentence says "вправе наравне с ним илищем".

**Rule:** we never correct the source. If the two official texts each name a number that the other one does not, the article is shown as "unconfirmed", and the report says that two texts do not agree. Among 43,040 pairs of texts since 2024 only art. 178 is such a case. A mistake in the words, as in the Housing Law, is not noticed by code.

## How often the law changes

The Labour Code had 19 editions in 2026. Since 2015, the median time between two editions is 22 days. From one edition to the next most text stays the same: between 25 August and 6 September, 217 of 227 articles were identical, and about 10% of the characters would need new embeddings.

A contract needs older editions too. Under Civil Code art. 383 it must comply with the mandatory rules in force **when it was signed**, and later rules change it only if the law says so.

### The night before 1 January 2027

On 31 December 2026 we asked for all 26 texts and their lists of editions once more. This was the first time that we saw the source change around a day on which many laws begin:

- **Kazakh texts can be ahead of the Russian ones.** Four acts had an edition for 1 January in Kazakh and none in Russian. For the Entrepreneurial Code the source already showed this future text as the current one.
- **Our rules held.** We imported it and kept using the earlier text for 31 December. Arts. 93-1, 139 and 149 differ. Exactly these three carried a notice in our Russian text that they change on 1 January. So from that day the Russian wording is not confirmed until the new one arrives.
- **The source can go back.** For the special part of the Civil Code it showed the Kazakh edition of 25 August again instead of the one of 21 October. We refuse this and mark the act in Kazakh as not confirmed until the source shows a text at least as new.

## Starting set of acts

| Act | ID | Edition | Articles | Russian text, characters |
|---|---|---|---|---|
| Constitution | `K2600000000` | 2026-03-15 | 96 | 81,000 |
| Civil Code, General Part | `K940001000_` | 2026-08-20 | 415 | 370,000 |
| Civil Code, Special Part | `K990000409_` | 2026-10-21 | 738 | 581,000 |
| Labour Code | `K1500000414` | 2026-09-06 | 224 | 376,000 |
| Entrepreneurial Code | `K1500000375` | 2026-10-21 | 343 | 657,000 |
| Civil Procedure Code | `K1500000377` | 2026-10-21 | 481 | 533,000 |
| Consumer Protection | `Z100000274_` | 2026-08-20 | 56 | 105,000 |
| Housing Relations | `Z970000094_` | 2026-09-14 | 143 | 288,000 |
| Limited Liability Partnerships | `Z980000220_` | 2026-08-13 | 75 | 116,000 |
| Languages | `Z970000151_` | 2026-07-12 | 35 | 38,000 |
| Personal Data | `Z1300000094` | 2026-09-14 | 41 | 64,000 |
| Artificial Intelligence | `Z2500000230` | 2026-08-25 | 31 | 29,000 |
| Legal Acts | `Z1600000480` | 2026-07-14 | 71 | 130,000 |

Together that is 2,749 articles in each language, 3,541 passages in Russian and 3,530 in Kazakh. Removed articles are not counted. The Law "On Legal Acts" was added as the thirteenth act, because it says which act wins when two disagree and when a law starts to apply. The Tax Code (848 articles, 2.45 million characters) is left out at first because it would add about 70% more text.

### Since when each act applies

| Act | Applies since | How we know |
|---|---|---|
| Constitution | 1 July 2026 | art. 94 |
| Civil Code, General Part | 15 July 1996 | **Date of the oldest edition in the source.** The code itself is from 27 December 1994. The resolution that put it into force (269-XIII) is not in the source. |
| Civil Code, Special Part | 1 July 1999 | art. 1 of Law 410 of 1 July 1999 |
| Labour Code | 1 January 2016 | art. 204 |
| Entrepreneurial Code | 1 January 2016 | art. 324 |
| Civil Procedure Code | 1 January 2016 | art. 505 |
| Consumer Protection | 19 August 2010 | art. 44: three months after the publication on 18 May 2010 |
| Housing Relations | 7 June 1999 | Not stated. Date of the oldest amended edition. |
| Limited Liability Partnerships | 16 July 1999 | Not stated. Date of the oldest amended edition. |
| Languages | 20 December 2004 | Not stated. Date of the oldest amended edition. |
| Personal Data | 26 November 2013 | art. 31: six months after the publication on 25 May 2013 |
| Artificial Intelligence | 18 January 2026 | art. 31: sixty calendar days after the publication on 18 November 2025 |
| Legal Acts | 19 April 2016 | art. 67: ten calendar days after the publication on 8 April 2016 |

Where the start is not stated, the date is later than the real one. A question about the time before it gets "not in force", which is wrong for those years, but nobody gets an old text as confirmed. At every import the code checks that the quoted sentence is still in the act.

## Not checked

- What happens to the six September records when a new edition appears.
- Access to the Reference Control Bank, and gov.kz as a second source.
- Whether the Kazakh and Russian texts of an article always say the same thing. The law requires both to be authentic (art. 24 of the Law "On Legal Acts"), so if they differ, our code must not choose. Only the numbers in them are compared.
