# Security

## Report a problem

Report it in private through
[GitHub's security advisories](https://github.com/FrkAk/chai/security/advisories/new), with the
version, what you did and what happened. Do not open an issue for it, and never attach a real
database, key or CV.

Only the newest version gets repairs.

## What chai protects

- **Your data.** It is in one file on your computer, with backups beside it. Chai gives parts of
  it to Claude Code, Codex or Antigravity only after you agree. The server listens on
  that computer only, until you open chai on your phone or change its address.
- **Sign-in.** Everything personal needs your password, a key or a device you signed in with a code.
  They are stored as hashes, keys expire, and repeated wrong passwords and codes are slowed down.
- **Devices.** A code from Settings signs in one device, once, within two minutes. The device cannot delete
  jobs, applications, papers or chats for good, or change your password, keys, backups or harnesses.
  You can sign it out in Settings.
- **Other websites.** Chai answers only at its own address and refuses writes that come from
  another site's page. The dashboard runs only its own scripts.
- **Keys.** A key does only what its kind allows. A **Help me** key cannot make a backup,
  mark an application as sent or delete jobs, CV entries or papers for good. It can remove a recorded
  reply and replace your lines in **What I look for**, **How to write for me** and **Facts about me**.
  Chai keeps your old list until you decide.
  Each change shows who made it. An **Everything** key shows as the owner.
  A key with **Everything** can do what you can: use it only for your own scripts.
- **Your harness sign-in.** Claude Code, Codex and Antigravity keep their own sign-in. Chai never
  reads or stores it.
- **Addresses.** For job sites, chai opens public addresses only and checks each redirect again. It opens no
  address that an agent or script with a **Help me** key names, until you have looked at it and started it.
- **Rules for agents.** A rule that an agent writes counts only after you accept it.
- **Employers.** Chai cannot apply for a job or write to anybody.

## What chai cannot protect

- **The file itself.** The database and the backups are not encrypted. Whoever can read your
  files can read them.
- **A harness or script outside chai.** Chai limits what its key can do in your workspace, not on your
  computer. Your harness may send what the agent reads to its AI provider.
- **Orders in an ad.** Chai marks what strangers wrote as data and leaves out hidden text. An agent
  can still be fooled, so check what it wrote. A connected agent can also still search the job
  sites chai knows and follow companies there. The sites see the search words and the
  company's name, and an agent that is fooled chooses these. It may also open the page of an ad
  with its own browser. Chai cannot check that address or slow down those visits.
- **The way to your phone.** With **Open chai on my phone**, chai also listens in the private networks you
  opened it in, with HTTPS. Your password and keys do not work there, only a code from Settings. The
  connection is encrypted, but chai makes its own certificate, so the phone cannot check whose computer
  answers. Somebody in the same network could pretend to be yours. Use it only in a network you trust, go
  on only if the warning names the address in Settings, and check the computer's name where you type the code.
- **An open port.** If you open chai to other devices in any other way, put it behind HTTPS.
