# The control center: the overview measured on the owner's three vaults

**Status:** measured once, on 2026-12-15 21:23 PST (2026-12-16T05:23Z), by roadmap step 1.6's coordinator, an agent.
**What was run:** `vault` with `action` `overview`, three calls in one running server of this checkout over stdio, on this machine's configuration; one `wiki_status` call in its `summary` view for the canary's state. Reads only: no evaluation, no loop pass, no probe, no model call, nothing billed, and `vault` never called with `use`, `add` or `create`.
**knotica's commit:** `80e9ba7` (the step's branch, rebased onto the integration branch at `0e863f6`).
**Condition:** taken on a day `memory-core` holds a canary band in use. Step 1.4 put it into use on 2026-12-15.

## The canary on `memory-core`

- State: `frozen`, 42 questions, **11 looks**.
- Band: `in_use`, spread 0.001480 over 10 repeats of 42 questions.
- Alarm: `quiet` ("Quiet: the canary's look at main generation 2 did not fall beyond its noise.").

The overview's answer holds none of this: it carries a signal only when the alarm has fired, and today it carries none for `memory-core`.

## Wall times

| Call | Seconds |
|---|---|
| first | 1.967 |
| second | 0.567 |
| third | 0.586 |

The first call of the session is the slow one. To learn how much it varies, five more sessions of the same three calls were run straight after, also read-only:

| Session | Seconds, in order |
|---|---|
| 2 | 1.186, 0.507, 0.501 |
| 3 | 0.517, 0.504, 0.503 |
| 4 | 0.502, 0.484, 0.584 |
| 5 | 0.583, 0.587, 0.588 |
| 6 | 0.592, 0.582, 0.585 |

Eighteen calls in all. A call in a server that has read the vaults takes about half a second (0.48 to 0.59 s over fifteen calls). The first call of a session took 1.97 s once, with the machine's file cache cold, 1.19 s in the next session, and about half a second after that.

## The bound

The specification's bound was 2 seconds, to be confirmed or changed by this measurement. **It is changed to 3 seconds.** Every one of the eighteen calls is within 2 seconds, but the slowest sits 33 milliseconds under it, on one sample of a cold start. A bound with that little room says more than one measurement supports. Three seconds is the first whole second that leaves room above the slowest call seen; it is a statement about these three vaults on this machine, with four topics between them, and not a promise at another size. At scale the step's verifier timed the same call on a fixture of 20 vaults of 20 topics, each with 500 commits a branch and a canary band in use: 5.3 to 6.4 seconds, against a bound of 60.

## Before and after, identical

The configured default was `decision-making` before the runs and `decision-making` after. The configuration file's digest (SHA-256, first sixteen hexadecimal digits) was `f6a7c0f05da6a79c` before and `f6a7c0f05da6a79c` after.

Before:

| Vault | Head | Changed files |
|---|---|---|
| `agentic-systems` | `329c31f` | none |
| `decision-making` | `c0e87d3` | none |
| `knotica-memory` | `c1a11af` | none |

After:

| Vault | Head | Changed files |
|---|---|---|
| `agentic-systems` | `329c31f` | none |
| `decision-making` | `c0e87d3` | none |
| `knotica-memory` | `c1a11af` | none |

The five further sessions left the same state: read again after them, the default, the digest and the three heads were the same, and no vault held a changed file.

## The answer

The third call's answer, as the tool gave it; `knotica overview --json`, run after the calls, printed the same object. Each score is on its topic's own golden set; two are never compared.

```json
{
  "vaults": [
    {
      "name": "agentic-systems",
      "default": false,
      "managed": "standalone",
      "status": "read",
      "last_activity": {
        "status": "read",
        "human": null,
        "agent": null,
        "gate": null,
        "policy": null,
        "unattributed": "2026-12-06T03:54:46Z"
      },
      "attention": {
        "blocked": 0,
        "waiting": 2,
        "running": 0
      },
      "topics": [
        {
          "name": "agentic-systems",
          "status": "read",
          "score": {
            "scalar": 0.9988100000000001,
            "generation": 6,
            "timestamp": "2026-07-25T06:12:46.702161+00:00",
            "harness_version": "c1d10c168a193fbdd4b7a6fdb32d7875d437f0d0d0668017f3d54bf5ec141490"
          },
          "band": {
            "state": "none"
          },
          "trend": {
            "direction": "unknown",
            "reason": "not_comparable"
          },
          "last_activity": {
            "status": "read",
            "human": null,
            "agent": null,
            "gate": null,
            "policy": null,
            "unattributed": "2026-12-06T03:54:46Z"
          },
          "signals": [
            {
              "kind": "gaps_awaiting_discovery",
              "urgency": "waiting",
              "lane": "fill",
              "count": 1
            },
            {
              "kind": "compile_ready",
              "urgency": "waiting",
              "lane": "improve",
              "count": 1
            }
          ]
        }
      ]
    },
    {
      "name": "decision-making",
      "default": true,
      "managed": "standalone",
      "status": "read",
      "last_activity": {
        "status": "read",
        "human": null,
        "agent": null,
        "gate": null,
        "policy": null,
        "unattributed": "2026-12-04T07:40:35Z"
      },
      "attention": {
        "blocked": 0,
        "waiting": 2,
        "running": 1
      },
      "topics": [
        {
          "name": "decision-making",
          "status": "read",
          "score": {
            "scalar": 0.9631666666666666,
            "generation": 23,
            "timestamp": "2026-12-04T07:40:00.751096+00:00",
            "harness_version": "6d9a19b55b55b897f9f95edda5445282ff9b80ed536b13851beb704f8443362d"
          },
          "band": {
            "state": "none"
          },
          "trend": {
            "direction": "unknown",
            "reason": "no_band"
          },
          "last_activity": {
            "status": "read",
            "human": null,
            "agent": null,
            "gate": null,
            "policy": null,
            "unattributed": "2026-12-04T07:40:35Z"
          },
          "signals": [
            {
              "kind": "pending_suggestions",
              "urgency": "waiting",
              "lane": "fill",
              "count": 51
            },
            {
              "kind": "compile_ready",
              "urgency": "waiting",
              "lane": "improve",
              "count": 1
            },
            {
              "kind": "runner_active",
              "urgency": "running",
              "lane": "improve",
              "count": 1
            }
          ]
        }
      ]
    },
    {
      "name": "knotica-memory",
      "default": false,
      "managed": "standalone",
      "status": "read",
      "last_activity": {
        "status": "read",
        "human": "2026-12-16T00:15:16Z",
        "agent": "2026-12-16T05:16:35Z",
        "gate": null,
        "policy": null,
        "unattributed": "2026-12-06T17:05:51Z"
      },
      "attention": {
        "blocked": 0,
        "waiting": 0,
        "running": 0
      },
      "topics": [
        {
          "name": "build-journal",
          "status": "read",
          "score": null,
          "band": {
            "state": "none"
          },
          "trend": {
            "direction": "unknown",
            "reason": "no_record"
          },
          "last_activity": {
            "status": "read",
            "human": "2026-12-07T03:44:11Z",
            "agent": "2026-12-16T05:16:35Z",
            "gate": null,
            "policy": null,
            "unattributed": "2026-12-06T03:59:20Z"
          },
          "signals": []
        },
        {
          "name": "memory-core",
          "status": "read",
          "score": {
            "scalar": 0.9644083333333333,
            "generation": 2,
            "timestamp": "2026-12-06T03:47:59.043801+00:00",
            "harness_version": "6d9a19b55b55b897f9f95edda5445282ff9b80ed536b13851beb704f8443362d"
          },
          "band": {
            "state": "in_use",
            "spread": 0.002880602951173224,
            "repeats": 10,
            "questions": 42,
            "measurements": [
              "20261210T043823Z-da2e1939",
              "20261211T031035Z-593dc5fc"
            ],
            "harness_version": "6d9a19b55b55b897f9f95edda5445282ff9b80ed536b13851beb704f8443362d",
            "golden_manifest_sha": "18d34d30108bd34dab2a8548679df07bb6e97a4a24adbae405bdad260fd2c364",
            "adopted_at": "2026-12-11T03:27:24.148877Z",
            "multiples": {
              "better": 2.0,
              "worse": 2.0,
              "alarm": 3.0
            }
          },
          "trend": {
            "direction": "unknown",
            "reason": "one_record"
          },
          "last_activity": {
            "status": "read",
            "human": "2026-12-16T00:15:16Z",
            "agent": null,
            "gate": null,
            "policy": null,
            "unattributed": "2026-12-06T03:47:59Z"
          },
          "signals": []
        }
      ]
    }
  ]
}
```

## What it shows

- The evidence base stands beside the owner's two other vaults in one read, their states side by side: 3 vaults, 4 topics.
- Every trend reads `unknown` today, each for its own reason: one topic's last two evaluations are not comparable, one has no noise band in use, one has no evaluation, and `memory-core`, the one topic with a band in use, has one evaluation so far.
- One vault has a running loop and two things waiting; one has two things waiting; the evidence base has nothing waiting.
