# Measure search and AI-service referral visits across releases

Use the last public release as the baseline and the candidate's published
revision as the comparison. Preserve local candidate experiments separately.
A local README edit cannot produce public search or AI referral traffic until
it is published.

This check measures visits arriving at the GitHub repository. Search rank,
search impressions and citations in AI answers need separate observations.
An increase in visits can also reflect announcements, seasonality or changes
in other projects that link to the repository.

## Save the public-release baseline

Before publishing, record the version, full revision, publication timestamp and
UTC retrieval timestamps. Save the responses to the existing read-only traffic
queries while the account has repository traffic access.

```bash
mkdir -p tmp/referrals-before
date -u '+%Y-%m-%dT%H:%M:%SZ' > tmp/referrals-before/retrieved-at.txt
gh api repos/voidmatcha/ui-clone-skills/traffic/views \
  > tmp/referrals-before/views.json
gh api repos/voidmatcha/ui-clone-skills/traffic/popular/referrers \
  > tmp/referrals-before/referrers.json
```

Retain these raw responses with the snapshot. Never copy authentication tokens
or unrelated account data into the evidence. Record the retrieval timestamp of
each response and collect them within five minutes. The snapshot contains the
view period and an explicitly declared referrer period. Confirm the intended
14-day scope before using that declaration. The referrer response is an
aggregate and does not provide daily dates, so the declaration alone cannot
prove exact daily attribution. Preserve that limitation in every report.

Use 14 consecutive completed UTC dates and collect on the following UTC date.
Exclude the date on which either measured release was published. The baseline
must end before the candidate's publication date. Save raw daily view records
to check that the declared period actually matches the available records.
A summary with `days: 14` is an assertion about that retained evidence.

## Write a snapshot

The following is a synthetic format example. Its counts are illustrative.
Use the actual full source revision and actual publication date in a report.

```json
{
  "repository": "voidmatcha/ui-clone-skills",
  "version": "0.8.16",
  "revision": "full-published-source-revision",
  "published_at": "2026-09-26T12:00:00Z",
  "retrieved_at": "2026-12-19T10:19:31Z",
  "period": {
    "first": "2026-12-05T00:00:00Z",
    "last": "2026-12-18T00:00:00Z",
    "days": 14,
    "count": 200,
    "uniques": 100
  },
  "referrers": {
    "retrieved_at": "2026-12-19T10:19:32Z",
    "window_first": "2026-12-05T00:00:00Z",
    "window_last": "2026-12-18T00:00:00Z",
    "reported_sources": 6,
    "selected": [
      {"referrer": "Google", "count": 70, "uniques": 50},
      {"referrer": "chatgpt.com", "count": 20, "uniques": 15}
    ]
  }
}
```

Keep the same source-selection rule for both snapshots, including all returned
search and AI-service referrers of interest. The comparator matches names
without case sensitivity. A source missing from the reported top referrers
remains unknown. Unique visitors can occur in more than one source, so do not
sum source-level uniques into a repository audience estimate.

## Compare after publication

Save a new snapshot after the first 14 complete UTC dates following candidate
publication. Keep the public version and revision distinct from the baseline.
Repeat collection with the same repository and method, then run the local
comparator from a checkout.

```bash
python scripts/verify/compare-referrals.py \
  --baseline tmp/referrals-before/snapshot.json \
  --candidate tmp/referrals-after/snapshot.json \
  > tmp/referrals-comparison.json
```

With only a baseline, omit `--candidate`. The command records the available
baseline, returns `INCOMPLETE` and exits 2. Invalid, overlapping or incomplete
periods also return `INCOMPLETE` and exit 2. A valid pair returns `COMPLETE` and
exits 0. This means the declared evidence is comparable, with the limitations
listed in the output. It does not mean that visibility improved. Input hashes
identify the snapshots used. A missing source gives a null difference.

Keep earlier evidence and each failed comparison. Do not replace missing
observations with zeros. The private development records may contain a
baseline-only result while the candidate is unpublished.

## Observe search rank and AI citations separately

Before changing public content, choose and freeze a small query panel that
covers the product's actual tasks, such as live URL reconstruction, scroll
animation comparison and visual mismatch diagnosis. Include branded and
unbranded queries. Record the query, engine or AI service, date, locale,
authentication state and device. Preserve the visible result and destination
URL. For AI answers, save the answer and cited URLs and record the model or
mode when visible. Repeat the same panel after publication and indexing.

Report observed positions, explicit citations, missing answers and blocked
observations separately. A referral from an AI service does not establish a
citation in an answer. Repeated queries can vary, so retain all observations
and state the number of repetitions. Do not infer general ranking gains from
one query or one answer.
