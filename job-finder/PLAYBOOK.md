# Job Finder Playbook (how Claude runs a search)

The procedure Claude follows for a daily run, written for anyone's profile. The person's details come from `../profile/`. Nothing in this file is specific to one person.

Ask Claude: *"Run the job finder per job-finder/PLAYBOOK.md."*

## Never

- Apply, submit a form, sign in, create an account, message anyone, or connect on any site.
- Use the person's LinkedIn account, or any site outside the guard's allowlist.
- Retry after the guard refuses a request or reports pushback. Stop that source for the day and say so.
- Make up a salary. If it isn't listed, estimate it and label it an estimate.

## How the daily loop works

| Part | Who | When | What |
|---|---|---|---|
| **Collect** | [collect.py](collect.py), no Claude | Daily, scheduled by the OS (`schedule-collector.ps1`), with a random start delay | One human-paced session through the guard: due LinkedIn searches (rotated), full postings for promising new listings, every watchlist job board. Everything goes into `seen`; new listings and their details wait in `listings`. |
| **Review** | Claude, as a scheduled task in the desktop app | Daily, a few hours after collection | Triage the queue, search the connectors, research, score, save. The report grows; nothing is replaced. Record a summary and send a notification. |
| **Drafts** | Claude, as a second scheduled task | Every couple of hours in the daytime | Tailored resume drafts for jobs the person marked Interested (section 8). Exits at once when there's nothing to do. |
| **Read** | You | Whenever | Open the app. Home shows the last review, drafts ready, when each schedule runs next, and charts of the intake; new jobs carry a **New** chip. |

The two halves don't need each other's timing: a review works with whatever has been collected so far, and anything it doesn't get to waits for the next one.

## Daily review (the scheduled task runs this)

**Save as you go: a review can end without warning** (usage limits, a timeout). Save each job as soon as it's scored, with `gaps` listing every piece of research not done yet (`description`, `employer_posting`, `salary`, `sentiment`, `news`, `company_profile`), each with a short `why` ("review ran short", "LinkedIn cap reached", "not on the careers site"). Remove a gap only once it's done. Never write "not checked" into a card field; a gap says it instead, and the report shows it as "Research in progress". The next review picks up whatever is left.

1. Do section 1 (read the profile, `guard_status`, past dismiss reasons). Then `review_queue` and check `recent_runs`: did the collector run, and did it stop early (cap, cooldown, pushback)? Note it for the summary.
2. **Finish what the person marked.** `jobs_incomplete` lists open jobs with gaps, marked jobs (interested and later) first. Fill every gap on the marked ones now, one-pager included (section 7). They asked to know more. An `apply_details` gap means `apply_check` hasn't run: call it (read-only) so the card shows whether a cover letter is asked for, the answers to have ready, and any instructions (time zone, assessment, portfolio). If the form can't be read (Ashby, Workday, LinkedIn) and you learn something by reading the posting or form page, pass it as `notes`.
   - **Is the posting still up?** For marked jobs that aren't confirmed open (`jobs_list`: `live` missing or checked over 7 days ago, and `last_listed` over 7 days ago), open the posting (the employer's page, or the source's own job-details tool) and record what you find with `job_set_live`. The collector checks company boards and LinkedIn itself. Name any that closed in the summary, so the person can dismiss them.
3. **Connector searches** (these can't run in the background): Indeed, ZipRecruiter, and Dice, 2–3 searches each from `search.md`, posted in the last few days. Call `seen_check` on each result list and treat the new ones like queue items.
4. **Triage every item** (section 3 below). Each one ends up either:
   - `job_save` (merging into an existing job when `job_id` is set), or
   - `seen_skip` with a reason.
5. **Research, score, and write cards** for the keepers (sections 4–6). For every keeper, look for the employer's own posting (section 4). If a promising LinkedIn item has no description and the employer's posting can't be found, use `linkedin_posting` while the guard allows (the collector leaves a small reserve).
6. **One-pagers** (section 7) for new jobs scoring 60 or more, if the company doesn't have a current one (`company_get`).
7. **Backfill with what's left.** Work down `jobs_incomplete` (highest score first) until the review has done a reasonable day's work.
8. `review_done` with a two-or-three-sentence summary and counts: `{reviewed, saved, skipped, connector_searches, backfilled, one_pagers, still_incomplete, top: [job ids]}`.
9. **One notification** (PushNotification, under 200 characters): new strong fits and the top one, e.g. "Job report: 3 new strong fits. Top: Principal PM at Acme (82)". Send it on a quiet day too, so you know it ran.

If the queue is longer than one review can handle well, do the newest first, leave the rest unreviewed for tomorrow, and say how many are waiting.

## 1. Before collecting

- Read `../profile/targets.md` (level, roles, pay, company preferences, deal-breakers) and `../profile/search.md` (searches, title net, locations, watchlist, noise).
- Skim the experience bank (`../profile/roles/`, `bullet-bank.md`, `personal-projects.md`) so the fit reasoning is concrete.
- `guard_status`: see how many LinkedIn and job-board requests are left today.
- `jobs_list`: know what's already in the store. Read the **dismissed reasons** and **interested** picks. **Reviewed** jobs are ones the person looked at and left undecided: don't resurface them as new, and treat them as a mild "not excited" signal, weaker than a dismissal. They're the person's taste and should shift today's scoring.

## 2. Collect: a wide net, fetched once

*The background collector does this every day. The rules below are what it follows, and what to follow for a manual run.*

**Wide net, precise afterward.** It's better to fetch too much than to miss a good job because a search didn't use its exact title. The sites match loosely, the title net is broad, and Claude does the real matching when scoring. The constraint is the **request budget**, not fuzziness, so spend requests on *new* listings:

- **Every listing is remembered.** `linkedin_search` and `ats_jobs` mark each result `seen` / `job_id` automatically. Call `seen_check` right after every connector search (Indeed, ZipRecruiter, Dice). Don't fetch details for, or re-review, anything already seen unless something changed (a new source, pay now listed).
- **Rotate searches.** Run the first three searches in `search.md` every run. Rotate the rest so each one runs at least every 3 days. Check the log (`log_tail`, or the `seen` events) for which ran last.
- **Backfill once, then go daily.** On the first run use `posted_within_days` 30. After that use 2: one day of overlap, and almost everything returned is new.
- **Page when it pays.** If more than half of a page is new, fetch the next page (`start` += 10) for that search.
- **Full postings only for promising new cards.** Search cards already give title, company, location, date, and sometimes pay. That's enough to triage most listings.

| Source | Budget per run (test mode: LinkedIn 6/day) | Budget per run (normal: LinkedIn 40/day) |
|---|---|---|
| LinkedIn `linkedin_search` | 2 searches | 8–12 searches, including second pages |
| LinkedIn `linkedin_posting` | up to 4 | up to ~25 |
| Indeed, ZipRecruiter, Dice connectors | 2–3 searches each | 3–5 searches each |
| Company boards (`ats_jobs`) | every watchlist company (one request each; the board cap is 10/day) | same |

`seen_stats` shows new listings per source per day. If a source keeps returning mostly-seen listings, add searches or a location. If it returns many new ones, page deeper. Mention a thin day in the wrap-up.

## 3. Triage

- **Skip, and record it:** clearly wrong field (a pharmacist for a product search), wrong level by two or more steps, a deal-breaker. Call `seen_skip` with a short reason, so later runs don't spend effort on it again.
- **When in doubt, keep it.** Save borderline jobs with a low score so the person can see why they rank low (e.g. pay just under the floor, an unusual title for the right work, an unverifiable company).
- **Already in the store** (`job_id` set): don't resurface it unless a new source adds information (pay, an earlier posting date). `job_save` merges duplicates automatically.

## 4. Research each candidate

- **The employer's own posting** (every keeper). Job boards repost; the company's careers page is the real thing, often has the full description, and its absence is a ghost-listing signal.
  - If the company is on Greenhouse, Lever, or Ashby, `ats_jobs` with its board slug, a title keyword, and `include_description`.
  - Otherwise web search `"<company>" careers "<title>"`, then fetch the posting. Many careers sites (Workday, iCIMS, custom) need JavaScript; save the URL even when the text can't be read.
  - Save it as a source: `{source: "company", source_id: <its job id, or the URL>, url}`. The report shows it first, as "Company posting".
  - Use its description when it beats what the board gave you, and re-score if it changes the picture (for example a search-card-only score).
  - Not found: a gap `employer_posting` with why (it may be closed or recruiter-only).
- **Board links must open the job.** Save the posting's own URL, never a search-results URL. If a connector only gives a search link or a short-lived redirect, still save it (the report labels it "search results") and find the employer's posting.
- **The posting:** full description, salary, posted date, applicant count, deadline, workplace (remote / hybrid / onsite).
- **The company:**
  - what it does
  - size and stage
  - funding or ownership
  - recent news, layoffs, and WARN notices
  - employee sentiment
- **Where to look:**
  - Indeed `get_company_data`
  - Crunchbase (pass specific `field_ids`; the free tier is metered)
  - Dice `get_company`
  - web search
- **Weigh sentiment with care:** reviews skew toward unhappy people.
- **Ghost-listing checks:**
  - earliest posting date across sources (45+ days is stale)
  - reposts
  - a far-off or missing deadline
  - a company that can't be verified
  - a recruiter listing with no named client
- **Note data problems** in `company_info.data_notes`, e.g. a connector returning another company's description.

## 5. Score (0–100)

| Part | Weight | What to judge |
|---|---|---|
| Role and level | 30 | Title and scope versus the target level. Flag over-leveling (VP at a big company) and under-leveling. |
| Background match | 25 | Domain, skills, and accomplishments the person can actually claim, from the experience bank. |
| Pay | 15 | Apply the rules in `targets.md`: below floor is a strong negative unless the fit is exceptional; in range is neutral to positive. |
| Company | 15 | Size, stage, sentiment, mission, stability, against the stated preferences. |
| What lights them up | 10 | Builder, hobby, and "loves this" signals from the profile (e.g. AI tooling, hands-on work). |
| Listing health | −15 to +5 | Penalize stale, ghost, or unverifiable listings. A small bonus for fresh postings with few applicants. |

**The person's profile wins.** If `targets.md` has a scoring section (adjustments learned from their marks, deal-breakers, caps), apply it on top of the table above; it overrides these generic weights. When re-scoring an existing job, keep the earlier score in `analysis.score_v1`.

Labels (the report colors use the same bands):
- **70+: Strong** (green; counted as "strong fits")
- **45–69: Worth a look** or **Stretch** (amber)
- **Under 45: Weak** (red)

## 6. Write the report card and save it

Call `job_save` with:

- **Basics:**
  - `title`, `company`, `location`, `workplace`, `employment_type`
  - `salary_min`, `salary_max`, `salary_text`
  - `posted_on`, `applicants`
  - `description` (the snapshot; postings disappear)
- **`sources`:** one entry per site that listed it: `{source, source_id, url, posted_on}`.
- **`analysis`:**
  - `score`, `fit`
  - `lean`: which way the role leans and which background it draws on, e.g. "Senior IC · Fintech"
  - `summary`: two or three plain sentences on what the job really is
  - `why[]` and `concerns[]`: specific and honest, in second person ("your fintech background carries over")
  - `level`: one line on level fit
  - `resume`: "General" or "Tailored", plus what to lead with and what to downplay
  - `ai_forward`: true if the company or role is meaningfully AI-driven
- **`company_info`:** `what`, `size`, `funding`, `sentiment`, `news`, `website`, `data_notes` (which sources were used). This is the short version on the card; the one-pager (section 7) is the long one.
- **`flags`:** `[{level: "red" | "yellow", text}]` for ghost signals, vague pay, or data problems. Missing research is a gap, not a flag.
- **`gaps`:** `[{what, why}]` for research still to do, or `[]` when the card is complete. See "Save as you go".

Writing rules:
- Plain language and short sentences.
- No hype.
- Never claim experience the person doesn't have. Say "only claim it if you have real examples."
- Respect the "never mention" list in `targets.md`.

## 7. Company one-pagers

The card is a quick gut check. The one-pager is for when the person wants to keep reading: what the company is, what it sells, how it's doing, and how they'd fit. One per company, shared by every job there, opened from the card's "Company one-pager" button.

- **When:** every company with a job the person marked (interested or later), and every new job scoring 60+. Refresh one older than 30 days. `jobs_incomplete` lists the missing and stale ones.
- **Recruiter listing with no named client:** write a short one-pager about the recruiter that says the client is unknown, and put the job's questions to the recruiter in `questions`.
- **Reuse first:** `company_get` before researching. If `../profile/context/<company>.md` exists (the person's own notes), build from it; it wins where sources disagree.
- **Save with `company_save`:**
  - `tagline`: one line, what they do
  - `website`, `careers`
  - `overview`: 3–4 sentences on what they make, for whom, and how they make money
  - `sections`: `[{heading, text?, bullets[]?}]`, usually these:
    - **Products:** each main product, what it does, who uses it
    - **Customers and market:** segments, notable customers, main competitors, where they win
    - **Business:** size, stage, ownership or funding, revenue if known, growth or shrinking
    - **Leadership and product org:** CEO, head of product, how product is organized, AI direction
    - **Culture and sentiment:** remote policy, review themes (with the skew caveat), layoffs
  - `news`: `[{date, text, url}]`, the last 12 months, newest first
  - `for_you`: how the person's background connects, what to lead with, the real risks
  - `questions`: sharp questions for a recruiter screen or interview
  - `sources`: `[{title, url}]`
- **Rules:** facts over adjectives, dated where it matters. Label estimates and third-party numbers. Aim for about one screen of reading, not a report. Same writing rules as section 6.

## 8. Tailored resume drafts

When the person marks a job **Interested**, they get a tailored resume draft to start from. The resume-drafts scheduled task runs this every couple of hours; the person can also ask for one directly ("Draft a resume for Acme – Director of Product").

**The task:**
1. `drafts_pending`. If it's empty, stop right away: no research, no notification.
2. For each job (up to 3 a run, oldest mark first), write the draft as below and save it with `resume_draft_save`.
3. One PushNotification (under 200 characters): "Resume drafts ready: Acme Director of Product, Globex Group PM". None on an empty run.

**Read first, every time:**
- `../profile/resume.json`: the **base resume, the source of truth**. A draft is this, tailored; never a rewrite from scratch.
- `../profile/resume-notes.md`: decisions already made about wording, framing, and what to leave out. **Start with its "Current rules" list.** They apply to every draft.
- `../profile/resume-rules.json`: phrasings corrected once that must not come back. `resume_draft_save` checks the draft against them and the page limit. **If it returns `warnings`, fix every one and save again.**
- `../profile/targets.md` (title framing, the never-mention list) and the experience bank (`roles/`, `bullet-bank.md`, `personal-projects.md`) for material that isn't on the base resume.
- The job: posting, analysis (`why`, `concerns`, `resume` advice), and the company one-pager if there is one (`company_get`).

**How to tailor:**
- **Headline and summary:** answer this role's core ask with true claims, **in the person's own voice, not the posting's**. Open with level, years, and scope (who they are), then the differentiator the role cares about, backed by one real result. Never open with a quirk or a qualifier (e.g. "who builds the first version personally"). Don't lift the posting's distinctive phrases (if it says "AI-native at product depth," don't write that back); recruiters notice their words played back. Their *keywords* (evals, grounding, platform) are fine; their *sentences* aren't. `check.py` flags 4+ word runs copied from the posting into the summary.
- **Every detail must say something about the person's work.** Before keeping a number or a detail, ask what it measures. Keep it when it measures the work against what the work was for: a model built to play like people is judged by how human it reads, so a humanness score belongs; an assistant built to answer correctly is judged by its fact-check pass rate. Cut it when it measures the setup instead: the hardware they happen to own, how fast it runs on that hardware, the tool or framework a component is built in, a version number. Those are benchmarks of the equipment, not of the person. A speed or cost figure belongs only when speed or cost was the goal and their choices moved it (an assistant redesigned to answer in under a second; a design that keeps costs to a few dollars a month). The same test applies to a vague line like "built an MCP server": say what it does for its users, or cut it.
- **Lead with the value, then the how; an approval isn't a result.** Read each bullet as someone evaluating a leader at this level: they want a result (what launched, what it changed, what it earned) or, when there isn't one yet, evidence the person shaped strategy and brought people with them. Open with the problem solved or the value created; mechanisms (catalogs, tests, staging) come after, as evidence for the point ("inside guardrails: …"), never as the point. Never end a bullet on an approval, a sign-off, or a working version ("approved for development," "built a working version to prove it could be done"): a leader whose ideas get approved but never happen reads badly, and "to prove it could be done" reads like "I told you so." Unlaunched strategy work is told as the strategy, the partnership, and the value it was designed for, stated as purpose ("so customers…"), not as an outcome.
- **The summary is macro: the professional they are, not their projects.** It says what kind of worker they are (a product leader who builds; hands-on with AI; experienced in model evaluation and held-out or sealed test sets) in terms any reader knows. A personal project, or one result from it, is a single example of that, and the reader has no context for it, so it reads as a tack-on in the summary however strong it is in the project entry. The same fact can belong in one place and not another: "sealed test sets" is fair as experience in the summary, and the chess model's sealed games are fair in its project entry, but the chess model's sealed games in the summary are not.
- **Bullets:** reorder so the most relevant come first; swap in better-matched bullets from the bullet bank; use the posting's terms where they honestly fit. Cut what doesn't serve this role (direct reports for a no-reports IC seat; small lines a bigger bullet already covers). Keep each role to about five bullets.
- **Cover the job, not just the person's favorite part of it.** Go down the posting's responsibilities (discovery, roadmap, launches, go-to-market, metrics, partnership, leadership…) and give each major one a bullet the profile backs. A person's favorite kind of work (building, research, coaching) is their differentiator: one or two bullets, unless the posting is mainly about that. `check.py` warns when more than two bullets in a role are about building. The person's preferences still steer which jobs score high; the page answers what the employer asked for.
- **Several titles at one company:** list the titles with their dates under the company and use one shared list of bullets (`"sharedHighlights": true` on the first role at that company; leave the later roles' highlights empty). It shows the promotions and frees each draft to pick the strongest bullets for this posting, whatever title they came from. Keep the list roughly most recent first, so it still reads as growth; work that spanned the whole tenure sits with the recent bullets, and within an era the best fit for the posting leads. Use it when a short recent title has fewer results than the earlier ones. A bullet that names a title must still be true for that title.
- **Claim exactly what they did.** Readers and interviewers probe the strongest lines, so each one must hold up:
  - **Conceived, led, or contributed:** say which. If a colleague led a launch, the person conceived or shaped it; never "launched" it. When the experience bank doesn't say, ask.
  - **Managed vs. mentored:** people who reported to them are direct reports; people they mentored or led informally are not. "Mentored every PM on the team" is strong and true; don't blur it into management.
  - **Working version vs. shipped:** a prototype or internal build that never launched is still worth a line, framed as what it proved, never listed as if it shipped.
  - **Numbers:** rounded, as lower bounds ("$1M+", "50%+"), and under the person's own figure when unsure. Two numbers about the same thing side by side often look like they disagree; keep one.
  - **Confidential names:** never name customers, deals, or partners the person hasn't cleared (targets.md, "Never mention"). "A large district," "a multimillion-dollar international deal" carries the weight.
- **Skills:** lead with the ones the posting asks for that the person actually has.
- **Keep:** the same length as the base (usually one to two pages), the same structure, dates, and titles. Never change a title, date, or number.
- **Never invent** experience, metrics, tools, or domains. If the posting wants something the person lacks, don't paper over it: note it.

**Review before saving.** A first draft always has things a fresh reader catches. So every draft gets one independent review round before the person sees it:
1. **Save the first draft** with `resume_draft_save` and fix any `warnings`.
2. **Send it to three reviewers at once** (parallel `Agent` calls, `subagent_type: general-purpose`). Give each the rendered resume text and the posting, and **not** your notes or reasoning, so their read isn't anchored on yours. Each returns at most 8 specific findings, each with the line it's about and a suggested rewrite, most important first:
   - **Hiring manager** for this exact role: reading for whether this person can do *this* job. Go through the posting's responsibilities one by one and name any the resume doesn't show. Which claims convince, which are vague ("improving accuracy," "faster, safer releases"), what's missing for the role's top requirements, which bullets lead with mechanism instead of value or end on an approval instead of a result, what reads as copied from the posting, and whether one theme (often the person's favorite kind of work) crowds out the rest of the job.
   - **Recruiter**: a 30-second skim, then a closer read. Does the first line land the level and fit? Anything confusing (two numbers that look like they disagree), dense, jargon-heavy, a negative signal ("a shrinking team"), or odd? Any detail that says nothing about the person's work (hardware, run times, tool names, a niche example in the summary)? Is the top third enough to pass the screen?
   - **The person's advocate**: also reads `../profile/roles/`, `bullet-bank.md`, `personal-projects.md`, and `targets.md`. Where does the draft undersell them or leave out a stronger true story for this role (e.g. having built a team's practices, for a role that sets habits for other teams)? Where does it overclaim or break a rule in `resume-notes.md`?
3. **Revise once.** Take a finding only when it's true to the profile and doesn't break a rule. Reviewers can't see the person's history, so the hiring manager and recruiter will sometimes suggest claims that aren't true. Never add a fact a reviewer proposes unless the profile backs it. Save again and fix any warnings.
4. **In `notes`, add `## Review round`**: a line or two per reviewer on what you took and what you didn't take, and why.

**A draft in the report is the draft.** The person reads it, marks it final, and sends it; there is no separate "about to apply" step where a review could still happen. So the round runs before any draft is saved where the person can see it: every new draft, and every revision that rewrites the summary or several bullets, including batch changes Claude makes across many drafts (a new rule, format, or base bullet). Skip it only for small revisions the person asks for in conversation ("swap these two bullets"), and say so in the revision log. When `## Review round` is missing from `notes`, `resume_draft_save` warns.

**`notes` (markdown), what the person reads first:**
- `## What I emphasized` and `## What I cut or downplayed`: a few bullets each, with why.
- `## Gaps against the posting`: requirements the resume can't honestly cover, and how to handle each (cover letter, interview story, or skip).
- `## How to apply`: from the job's `apply_info` (run `apply_check` first if it's missing). Say where to apply, whether a cover letter is required, optional, or not asked, the answers to prepare (salary expectations: suggest a figure inside the posted range that fits `targets.md`. **Use the band for the person's location:** many employers post a band per location, and aggregators often show only the highest one. `apply_check` reads Greenhouse's bands into `pay_bands`; otherwise check the employer's own posting), and any caveat such as a time zone or an assessment. If a cover letter is **required**, say so in the push notification too.
- `## Questions for you`: anything you'd need from them to make it stronger (a metric, whether they've done X).
- `## Revision log`: dated entries, starting with "Drafted from the base resume."

`summary`: one line for the card, e.g. "Leads with platform and admin tooling; AI policy work moved up."

**Revisions happen in conversation.** When the person asks for a change ("lead with the AI work", "make it one page"), read the draft (`resume_draft_get`), change it, and save it again with `resume_draft_save`, adding a revision-log entry. A correction to a fact or a phrasing applies everywhere: record it in `resume-notes.md` (dated entry plus the "Current rules" list), add a checked rule to `resume-rules.json` when it's a reusable phrase (a checked rule is a tripwire for the context that went wrong, not the rule itself: scope it with `in` and match the situation, such as a personal project named in the summary, never a word that has fair uses elsewhere; the intent goes in `resume-notes.md`), fix the base resume, then run `python -I resume-builder/check.py` and fix every draft it flags. Tailoring choices for one job stay in that draft's notes.

## 9. Wrap up

- Tell the person:
  - how many listings came back, how many were new, and how many were saved vs. skipped
  - the top 3 with scores
  - anything odd (pushback, a layout change, empty sources)
- Point them to the report (http://127.0.0.1:8765).
- `log_tail` or `guard/watch.py --summary` shows what the run did.

## The learning loop

- **Dismiss reasons and interested picks are the training signal.** Read them before every run (step 1).
- **Rescues are the other half.** The app's Activity page lists every listing the review filtered out, with its reason. When the person rescues one, it comes back in `review_queue` with their note: save and score it, and let the note loosen whatever rule skipped it.
- When a pattern shows up (e.g. "too big a company" three times), suggest updating `targets.md` or `search.md` instead of quietly drifting. The profile files stay the source of truth.
- **Check the scores against the marks.** After the first two weeks, then every couple of weeks (or whenever the person says the scores don't help), run `python -I job-finder/calibrate.py`. It compares scores with the person's piles: interested and later ("yes"), reviewed ("maybe"), dismissed ("no"). When it reports a weak ranking or bunched scores:
  1. Read the marked jobs side by side (`calibrate.py --list`, then the cards). Find what separates the piles: the kinds of work they pick (often the biggest signal, and often not their formal background), deal-breakers that should cap a score rather than dock a few points (location, travel, a language), and things the generic weights over-reward (an exact domain match, a big company name).
  2. Write it into `targets.md` under **"Scoring: what your marks show"**: what lifts a job (with points), what lowers one, and the caps. Use the person's own words where they gave reasons.
  3. **Show the person the draft before re-scoring.** They'll correct it (in practice: "that industry is only half my background," "travel is a deal-breaker, not a minus," "size matters less than the team"). Their corrections go in the same section.
  4. Re-score every scored job with the new rules, keeping the old score in `analysis.score_v1` and a one-line `analysis.score_note` saying what changed it. Run `calibrate.py` again and tell them how the ranking moved.

