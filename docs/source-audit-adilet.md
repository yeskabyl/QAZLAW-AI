# Source audit: adilet.zan.kz

What the main legal source really returns, and what our code must do about it. Checked on 22–23 December 2026 with a small number of requests, about one per second, on paths that `robots.txt` allows. Statements about the law are my reading of the published Russian texts and need a lawyer's confirmation.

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
| The Kazakh title field sometimes holds Russian text. | Check the language of titles. |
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

**Rule:** the text for a date is the latest edition dated on or before it, provided the act itself had started to apply. If that start date is not established, the article is "unconfirmed". In this project "in force" means "applies", not "signed". The rule for editions was tested on one act, and Phase 4 repeats the test on at least five.

### Notices inside the text

The Russian texts of the twelve acts below contain 61 notices from the publisher. By a rough count, 25 of them give a plain date for a change. The others include:

- provisions that start to apply only after another law does (Entrepreneurial Code, for example art. 22);
- provisions suspended for three years with a temporary wording (Labour Code arts. 26, 52, 53);
- wording that applies only to towns and villages with more than 2,000 people (Civil Code, General Part);
- a provision under review by the Constitutional Court (Labour Code art. 26).

There are also 16 notes about Constitutional Court rulings.

**Rule:** only a notice that announces a change to the printed text on a stated date is turned into a date. Every other notice makes the article "unconfirmed", and the user sees the notice itself.

### Every article number is accounted for

A missed article is a silent error, so every number from 1 to the last one must be either present or explained by an exclusion notice. On the twelve acts and the Tax Code this check found 65 gaps. Notices explained 64. The last one was a real parser mistake: Civil Code art. 147, the definition of a transaction, had run together with a chapter title.

The check cannot see a missing inserted article (such as 146-5) or a missing end of the act. For those, the importer compares the list of articles with the previous edition. It refuses an act with an unexplained gap or loss.

## How often the law changes

The Labour Code had 19 editions in 2026. Since 2015, the median time between two editions is 22 days. From one edition to the next most text stays the same: between 25 August and 6 September, 217 of 227 articles were identical, and about 10% of the characters would need new embeddings.

A contract needs older editions too. Under Civil Code art. 383 it must comply with the mandatory rules in force **when it was signed**, and later rules change it only if the law says so.

## Starting set of acts

| Act | ID | Edition | Articles | Russian text, characters |
|---|---|---|---|---|
| Constitution | `K2600000000` | 2026-03-15 | 96 | 83,000 |
| Civil Code, General Part | `K940001000_` | 2026-08-20 | 424 | 405,000 |
| Civil Code, Special Part | `K990000409_` | 2026-10-21 | 744 | 638,000 |
| Labour Code | `K1500000414` | 2026-09-06 | 227 | 404,000 |
| Entrepreneurial Code | `K1500000375` | 2026-10-21 | 380 | 704,000 |
| Civil Procedure Code | `K1500000377` | 2026-10-21 | 490 | 584,000 |
| Consumer Protection | `Z100000274_` | 2026-08-20 | 59 | 112,000 |
| Housing Relations | `Z970000094_` | 2026-09-14 | 168 | 313,000 |
| Limited Liability Partnerships | `Z980000220_` | 2026-08-13 | 76 | 124,000 |
| Languages | `Z970000151_` | 2026-07-12 | 38 | 41,000 |
| Personal Data | `Z1300000094` | 2026-09-14 | 41 | 68,000 |
| Artificial Intelligence | `Z2500000230` | 2026-08-25 | 31 | 32,000 |

Together that is 2,774 articles, or about 3,600 chunks per language. The Tax Code (848 articles, 2.45 million characters) is left out at first because it would add about 70% more text. The counts come from the prototype parser, which misses at least art. 147.

## Not checked

- The edition rule on acts other than the Labour Code.
- What happens to the six September records when a new edition appears.
- Access to the Reference Control Bank, and gov.kz as a second source.
- Whether the Kazakh and Russian texts of an article always say the same thing. The law requires both to be authentic (art. 24 of the Law "On Legal Acts"), so if they differ, our code must not choose.
