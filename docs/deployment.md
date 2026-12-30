# Deployment

How to run the platform on a server that other people reach over the internet. To try it on your own computer, the [README](../README.md) is enough.

**What was tried and what was not.** `python deploy/check.py` starts such a server on one computer. It tries HTTPS, the limits, contracts, a backup, and the way back into an empty installation, and the CI repeats it with every pull request. It uses the domain `localhost` and a certificate of its own. The search model, the import of the law and an update were tried by hand in an installation without the proxy. A real domain with a certificate from Let's Encrypt was never tried, because there was no server. Neither was an installation with many users.

## What you need

- A Linux server with 2 processor cores, 4 GB of memory and 20 GB of disk.
- [Docker Engine](https://docs.docker.com/engine/install/) 28 or newer with its Compose plugin.
- A domain whose address points to the server, and the ports 80 and 443 open to the internet.
- For answers and contract reviews a Claude API key. Set a spending limit in the Claude Console.
- **Legal advice before real users come,** see [the last section](#before-real-users).

## Set it up

```bash
git clone https://github.com/yeskabyl/QAZLAW-AI.git
cd QAZLAW-AI
cp .env.example .env
```

In `.env`, enter your key and take away the `#` before the three lines for a server:

```bash
COMPOSE_PATH_SEPARATOR=:
COMPOSE_FILE=docker-compose.yml:docker-compose.server.yml
QAZLAW_DOMAIN=law.example.com
```

From now on every `docker compose` command in this folder uses both files. The rest is the same as on your own computer:

```bash
docker compose up -d --build --wait
docker compose run --rm worker python -m app.cli download-model   # once: 590 MB
docker compose run --rm worker python -m app.cli import-laws      # once: hours, see below
docker compose run --rm worker python -m app.cli add-user you@example.com
```

Then open `https://law.example.com` and sign in.

The import kept all 12 processor threads of a laptop busy for about two hours. On two cores it was not measured; expect it to need a night or more. If the connection to the server breaks, start the command again: it goes on from there. The law of today comes first, and the command says when the platform can be used.

The second file changes four things:

- **A proxy (Traefik) answers on the ports 80 and 443.** It gets a certificate from Let's Encrypt, renews it and sends every visitor to HTTPS. No other port is open any more, not even for programs on the server itself.
- **Each network address has limits:** 10 attempts to sign in per minute, and 30 requests per second and 100 at the same time. The last two are counted for the page and for its data separately. The platform's own limits count per user and cannot stop somebody who has no account.
- **The platform runs in production mode.** The session cookie works only over HTTPS, and the description of the API is closed.
- **Visitors with IPv6 keep their own addresses.** Otherwise they would all share one limit.

## Save the encryption key now

The first start creates a random key. Contracts, and everything that the agents read, are encrypted with it. **Without the key nobody can read the contracts in a backup, not even you.** Show it once and keep it in a password manager, not beside the backups:

```bash
docker compose run --rm secrets cat /run/qazlaw/qazlaw_encryption_key
```

The key also lies on the server, in the volume `secrets`. So the encryption protects a stolen backup or a copied disk of contracts. It does not protect a server that somebody has taken over.

## Backups

```bash
docker compose run --rm backup          # saves everything into ./backups
docker compose run --rm backup list
```

A backup is a folder with the database, the encrypted contracts and their checksums. The platform keeps running meanwhile. With all thirteen acts and hardly any contracts it took 55 MB. A line for `crontab -e` that saves every night at three:

```
0 3 * * * cd /srv/QAZLAW-AI && docker compose run --rm -T backup >> /var/log/qazlaw-backup.log 2>&1
```

- **Copy the folder to another computer.** A backup on the same disk is lost together with the disk. `QAZLAW_BACKUP_DIR` in `.env` sets another place. On Linux the backups belong to `root` and nobody else may read them, so copy and delete them with `sudo`.
- **Protect it like the server itself.** Contracts are encrypted, but the questions of the users and what the agents concluded are not.
- **Backups older than 14 days are deleted** (`QAZLAW_BACKUP_DAYS`). So a contract that its owner deletes is gone from the backups two weeks later. If you copy backups elsewhere, delete the old copies there as well.
- The key, `.env`, the search model and the certificate are not in the backup. The last two are simply downloaded again.

## Bring a backup back

On a new computer, first copy the project, your `.env` and the folder `backups`. Then, before the first start:

```bash
docker compose build
docker compose run --rm secrets python -m app.core.init_secrets /run/qazlaw --old-key   # asks for the key
docker compose run --rm backup list
docker compose run --rm backup restore 2026-12-24T03-00-00Z
docker compose up -d --wait
docker compose run --rm worker python -m app.cli download-model
docker compose run --rm worker python -m app.cli check-contracts   # opens every contract once
```

A backup is only brought back into an installation without users, and only if the key fits. Nothing is changed before everything has been read and checked. If the platform was started before the old key was in place, it has a key of its own. Then `docker compose down --volumes` deletes this new, empty installation, and you can begin again.

**Try this once before you need it,** on another computer.

## Updates

```bash
docker compose run --rm backup
git pull
docker compose up -d --build --wait
```

The database is brought up to date by itself. There is no way back except the backup: check out the old version and restore into an empty installation.

If the rules for reading the legislation have changed, the worker reads the acts again at its next daily check. Until then the old texts stay in use.

## Look after it

| Question | Command |
|---|---|
| Is everything running? | `docker compose ps` |
| Does the platform answer? For a monitoring service | `https://law.example.com/health/ready` says `ready`, or answers with the status 503 |
| How fresh is the law? | `docker compose run --rm worker python -m app.cli laws` |
| What went wrong? | `docker compose logs --since 1h` |
| How full is the disk? | `docker system df` |

- **The logs contain no questions and no texts of contracts.** They hold IDs, sizes, times and outcomes. Docker keeps the last 100 MB of each service.
- **If the source cannot be reached for a week,** all articles are shown as "not confirmed". The page also shows when the law was last checked.
- **A new password** or a disabled account ends all sessions of that user at once: `python -m app.cli --help`.

## The demo on GitHub Pages

<https://yeskabyl.github.io/QAZLAW-AI/> shows the page of this repository with four recorded tasks. GitHub Pages only hands out files. It cannot run the API, the database, the search or the agents, so the demo is not a deployment of the platform: nobody can ask, upload or sign in there, and every page says so.

What it shows are the answers that the API gave for real tasks, word for word, with their reports and the complete record of the agents. They are in `web/demo/`. [How these examples were made](examples/README.md) says who played the agents.

The workflow `pages.yml` builds and publishes it after every change of `main`. In a copy of the repository, choose "GitHub Actions" once as the source in Settings, Pages. To see it on your computer:

```bash
cd web
NEXT_PUBLIC_DEMO=1 npm run build
python -m http.server --directory out 8080
```

To record other tasks, start the platform, let it finish them, and give their numbers from the address of the page to `node scripts/record.ts explained` or `found` (with an analysis, or without a model). The folder is public, so use only invented facts and contracts.

## Before real users

These points are not technical, and an AI assistant wrote them down, not a lawyer. Ask one.

- **Where the data lies.** The Personal Data Law seems to require storage in Kazakhstan (art. 12), so the server should be there.
- **What goes abroad.** Questions and approved contracts are sent to the Claude API, which is outside Kazakhstan (art. 16 of the same law). Personal data is hidden first, but not perfectly, see [section 10 of the architecture](architecture.md#10-security). The provider keeps requests for 30 days.
- **What users have to be told.** Reports say that AI produced them, which art. 21 of the AI Law appears to require. A privacy notice and terms of use are missing.
- **The licence.** If you change the code and let others use it, even only over the internet, you must offer them your changed source code. The page links to this repository; change the link if you change the code (`SOURCE_CODE` in `web/components/shell.tsx`).
- **Quality.** No lawyer has checked the answers, and no real model has been measured yet. [Section 12 of the architecture](architecture.md#12-evaluation) shows what is known.
