---
title: Privacy · KeelSpec
description: Short version: an email address if you type one into a form, and aggregate page counts. No third-party trackers and no advertising networks. The playground uses two cookies and sends live runs to a model.
url: https://keelspec.com/privacy.html
---
# What this site collects.

Short version: an email address if you type one
 into a form, and aggregate page counts. No third-party trackers and no advertising
 networks. The only cookies are the playground's two, set when you use it.

## If you subscribe

The form stores the email address you enter, the word `landing` to record
 where it came from, the time, and a salted one-way hash of your IP address used only for
 rate limiting. The hash cannot be reversed to an IP.

The address is used to send release notes and news about new diagnostic codes, no more
 than monthly. It is not sold, rented, or shared. Every email carries an unsubscribe link,
 and you can ask for deletion at any time at the address below.

## If you use the playground

The [playground](/playground.html) gives your browser a private copy of the
 example, kept on our server and identified by a random cookie (`play_sid`).
 Your copy, your edits and your run records are deleted 24 hours after you last use them.

Before a live run it asks for an email address. That address joins the list above
 with the word `playground`, and a signed cookie (`play_email`, 30
 days) remembers that you gave it. Run limits are counted against one-way hashes of the
 address and of your IP address, never the values themselves.

A live run sends the spec in your copy, including anything you typed into it, and the
 synthetic case data to a language model through FifeRouter, a model router. The
 router passes it to the model provider it selects. So do not type anything into the
 playground that you would not want a third party to see. Run records keep step names
 and outcomes, never prompts or replies. Validate and Simulate never leave our server.

## Analytics

Page views are counted with a self-hosted, cookieless analytics instance running on the
 same server as this site. It records the page URL, referrer, rough screen size, and a
 country derived from the IP address, which is not stored. Nothing follows you to other
 sites, and no data leaves this server.

## Third parties

There are none on this site, apart from the playground's live runs described above.
 Fonts, stylesheets and scripts are all served from
 `keelspec.com`, so your browser makes no request to any other host while
 reading it — no font CDN, no analytics vendor, no tag manager, no embedded
 widgets. Nothing about your visit reaches anyone but us.

## Hosting

The site runs on a server in the European Union. Standard web server logs (IP address,
 request line, user agent) are kept briefly for operational and security purposes and then
 rotated away.

## Your rights and contact

You can ask what is stored about you, ask for a copy, or ask for it to be deleted.
 Open an issue on [GitHub](https://github.com/tarvitave/keelspec/issues), or
 write to the address listed in the repository.

[Back to the front page](/)
