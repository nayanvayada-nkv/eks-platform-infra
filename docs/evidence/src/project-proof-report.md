# Zero Trust EKS Platform: Project Proof Report

<p class="sub">Personal project by Nayan. Real AWS runs on 28 Nov 2026 (run day 1) and 3 Dec 2026 (run day 2),
account 464243369696, region Mumbai (ap-south-1). Every screenshot in this report is real output captured
from AWS, the Kubernetes cluster or GitHub on those days. Last updated: 3 Dec 2026.</p>

<div class="simple" markdown>
**How to read this report.** Each section has the same shape: *what it is in simple words*, *why we need it
(the security reason)*, *how we proved it on AWS*, and *the screenshot*. Section 9 lists every problem we hit
and how we fixed it. Section 10 is honest about what is not done yet. A fresher can read it top to bottom.
</div>

## 1. What problem does this project solve?

Imagine **QuickCart**, a small online grocery shop (a fictional company used as the example in all guides).
QuickCart's app runs in the cloud. Things that go wrong for companies like QuickCart every day:

| Real-world problem | What usually happens | What this platform does |
|---|---|---|
| A developer's laptop or a CI token is stolen | Attacker pushes a bad image and it runs in production | Only images **built by our pipeline and signed with our KMS key** can run (Cosign + Kyverno) |
| Someone uses an image from Docker Hub with malware | It runs, because nobody checks | Kyverno allows **only our own ECR registry**, by digest |
| One hacked pod talks to every other pod | Attacker moves sideways through the cluster | **Zero Trust network**: mTLS between pods (Istio ambient) + NetworkPolicy deny-by-default |
| Database password leaks from a config file | Attacker reads all customer data | **No passwords at all**: apps log in to Aurora and Valkey with 15-minute IAM tokens |
| A pod steals the server's AWS keys | Attacker controls the AWS account | IMDSv2 hop limit 1 + **one small IAM role per app** (Pod Identity) |
| A cheap spot server is taken back by AWS | Website goes down | Karpenter replaces nodes, **PodDisruptionBudgets** keep at least one copy running |
| The bill explodes | Surprise invoice | Spot nodes, scale-to-zero database, CPU limit, **$10 budget alert**, destroy when idle |
| A whole region fails | Business stops | **DR copy in Frankfurt** (code ready, drill not yet run) |

<div class="simple" markdown>
In one sentence: **this platform makes sure only trusted code runs, every connection is checked, nobody holds
long-lived passwords, and the system heals itself when servers die, at a dev cost of about $1 per hour.**
</div>

## 2. The architecture in simple words

![Full architecture](../../architecture-full.png)

Think of it as layers of locks, from the outside in:

1. **Edge:** CloudFront + WAF (web firewall) in front; the load balancer is private. *(Blocked on this account, see section 10.)*
2. **Network:** private subnets, the Kubernetes API only reachable from one IP, VPC flow logs.
3. **Identity:** GitHub logs in to AWS with OIDC (no keys), each pod gets its own small IAM role.
4. **Supply chain:** test, scan (Trivy), SBOM, sign (Cosign with a KMS key), deploy by digest through Git (Argo CD).
5. **Cluster:** Pod Security "restricted", Kyverno policies, Istio mTLS, NetworkPolicy.
6. **Data:** Aurora PostgreSQL + Valkey cache, encrypted with KMS, IAM-token logins, TLS verify-full.
7. **Watch:** GuardDuty, Security Hub, Config, Prometheus (AMP), logs, traces, alerts by email.

<div class="glossary" markdown>
**Words you will see.** *EKS*: AWS-managed Kubernetes. *Pod*: one running copy of an app. *Node*: a server
that runs pods. *Karpenter*: adds and removes servers automatically. *Spot*: spare AWS capacity, ~70% cheaper,
but AWS can take it back with 2 minutes' notice. *Argo CD*: deploys whatever is in Git (GitOps). *Kyverno*:
the cluster's security guard that checks every new pod. *Digest*: the unique fingerprint (`sha256:...`) of an
image; unlike a tag such as `latest`, it can never point to different code. *Terraform*: code that creates the
AWS resources. *FIS*: AWS Fault Injection Service, used to break things on purpose.
</div>

## 3. Run day 2 at a glance (3 Dec 2026)

| Time (UTC) | What happened |
|---|---|
| 06:30 | Checked the AWS identity (IAM user, not root) and started from an empty account |
| 06:35 | Phase 0: bootstrap applied (13), Terraform state moved into its own encrypted S3 bucket |
| 06:40 | Supply chain (6), security (26), network (35) |
| 06:55 | EKS (50), edge (12 of 13), data (22), observability (20), platform (7) |
| 07:20 | Image pipeline: test, Trivy, SBOM, push, Cosign sign + verify, deploy PR opened |
| 07:40 | App live: write to Aurora, read from database then from cache |
| 07:44 | Game day starts: pod crash, Kyverno down, stolen credentials, spot loss, system node loss |
| 09:13 | Last experiment (system node loss) passed |
| 09:30 | Proof captured, then everything destroyed at the owner's request |

Every Terraform plan was checked before apply: it had to say *"N to add, 0 to change, 0 to destroy"*, or the run stopped.

![Apply results](../2026-12-03/screenshots/26-apply-results.png)

![Who ran it](../2026-12-03/screenshots/01-identity.png)

<div class="why" markdown>
We ran everything as an **IAM user with limited rights, never the root account**. Root cannot be limited by
any policy; if its keys leak, the whole account is lost.
</div>

<div class="pagebreak"></div>

## 4. Phase by phase: what we built and how we proved it

### Phase 0: Bootstrap (the foundation)

<div class="simple" markdown>
Before anything else we need a safe place to keep Terraform's memory (the *state file*). Bootstrap creates an
S3 bucket encrypted with its own KMS key, with versioning, public access blocked, and a lock file so two people
cannot change the same thing at once. It also creates the GitHub OIDC login so CI never needs AWS keys.
</div>

**Proof:** bootstrap applied (13 resources), and its own state was moved into the bucket it created.

![Terraform stacks](../2026-12-03/screenshots/25-tf-states.png)

### Phase 1: Network + EKS + Karpenter

<div class="simple" markdown>
A private network (VPC) across 3 data centres (availability zones), an EKS cluster, two small always-on servers
for system tools, and Karpenter, which buys cheap spot servers only when apps need them.
</div>

<div class="why" markdown>
Servers sit in private subnets (no public IP). The Kubernetes API accepts connections from one IP only.
IMDSv2 with hop limit 1 stops pods from stealing the server's AWS credentials.
</div>

![Nodes](../2026-12-03/screenshots/02-nodes.png)

![Karpenter](../2026-12-03/screenshots/24-karpenter.png)

### Phase 2: Secure supply chain (code to running app)

<div class="simple" markdown>
When code is pushed, GitHub Actions tests it, builds the image, scans it for known vulnerabilities and leaked
secrets (Trivy), writes a list of everything inside (SBOM), pushes it to our private ECR, **signs it with a key
that never leaves AWS KMS**, and opens a pull request that changes one line: the image digest. Merging that PR
is the approval to deploy; Argo CD then rolls it out.
</div>

<div class="story" markdown>
QuickCart's developer changes the checkout code. Ten minutes later a PR appears: "deploy(backend): dev -> 3cc7165".
The reviewer sees exactly one line changed, the new signed digest, and clicks Merge. No one ever ran `kubectl`
by hand, and rolling back is just reverting that commit.
</div>

![Pipeline run](../2026-12-03/screenshots/50-github-actions-run.png)

![Deploy PR](../2026-12-03/screenshots/51-github-deploy-pr-26.png)

![ECR images and signatures](../2026-12-03/screenshots/07-ecr-images.png)

![Running digest](../2026-12-03/screenshots/06-image-digest.png)

<div class="why" markdown>
GitHub logs in to AWS with **OIDC** (short-lived tokens, only from the `main` branch of this exact repo, matched
by its immutable owner/repo IDs). There are no AWS keys in GitHub to steal.
</div>

### Phase 3: Zero Trust inside the cluster

<div class="simple" markdown>
"Zero Trust" means *never trust, always verify*. Being inside the cluster gives you nothing for free. Three
guards check every pod and every connection:
**Pod Security** (no root, no privilege escalation), **Kyverno** (only our signed images, by digest, with limits),
and **Istio ambient + NetworkPolicy** (encrypted mTLS between pods, and only allowed paths).
</div>

**Proof:** we tried to sneak in bad pods. Each one was refused by the right guard:

![Kyverno and Pod Security denials](../2026-12-03/screenshots/40-kyverno-denials.png)

![Kyverno policies](../2026-12-03/screenshots/09-kyverno-policies.png)

![Istio mTLS and authorization](../2026-12-03/screenshots/10-peerauth.png)

![Network policies](../2026-12-03/screenshots/11-netpol.png)

On run day 1 we also proved the strongest case: **an image from our own ECR, by digest, but not signed** was
refused with *"image is not signed with the project Cosign key"*.

### Phase 4: Data (Aurora + Valkey) with no passwords

<div class="simple" markdown>
The app stores orders in Aurora PostgreSQL (a managed database that scales to zero when idle) and caches
reads in Valkey (an open-source Redis). The app never holds a password: it asks AWS for a 15-minute login
token using its own IAM role. Connections use TLS with full certificate checking.
</div>

**Proof:** write an order, read it back. The first read comes from the **database**, the next ones from the
**cache**:

![App test](../2026-12-03/screenshots/30-app-test.png)

![Aurora](../2026-12-03/screenshots/12-aurora.png)

![Valkey](../2026-12-03/screenshots/13-valkey.png)

### Phase 5: Account security and the edge

<div class="simple" markdown>
GuardDuty watches for attacks (including inside EKS at runtime), Security Hub scores us against AWS best
practices, Config records every change, and a budget alarm emails us before money runs away. The WAF (web
firewall) blocks common attacks such as SQL injection and Log4j, and rate-limits each IP.
</div>

![GuardDuty](../2026-12-03/screenshots/14-guardduty.png)

![Security Hub](../2026-12-03/screenshots/15-securityhub.png)

![WAF](../2026-12-03/screenshots/16-waf.png)

![Budget](../2026-12-03/screenshots/19-budget.png)

### Phase 6: Observability (seeing what happens)

<div class="simple" markdown>
Prometheus collects numbers (requests, errors, latency) and sends them to Amazon Managed Prometheus; Fluent Bit
ships logs to CloudWatch; OpenTelemetry sends traces to X-Ray. Alert rules fire when the error budget burns
too fast (SLO burn-rate alerts), and the email goes through SNS.
</div>

![Prometheus workspace](../2026-12-03/screenshots/17-amp.png)

![All pods healthy](../2026-12-03/screenshots/05-all-pods.png)

![Argo CD apps](../2026-12-03/screenshots/03-argocd-apps.png)

<div class="pagebreak"></div>

## 5. Game day: we broke it on purpose

<div class="simple" markdown>
A **game day** is a planned drill: say what you expect, break something, measure, restore, write it down.
It is how real SRE teams find weak spots *before* customers do. Traffic was running the whole time
(requests every 0.1-0.2 s through the Istio ingress gateway), so we could count errors exactly.
</div>

| # | What we broke | Expected | What really happened | Result |
|---|---|---|---|---|
| 1 | Deleted a backend pod | No errors, new pod < 60 s | 450 / 450 requests OK, new pod Ready in **8 s** | Pass |
| 2a | AWS took back the spot server (FIS) | No errors | Both app copies **and** the only gateway were on that server: **~60 s outage** | **Fail, fixed** |
| 2b | Same, after the fix | No errors | **0 errors**, 1493 / 1500 OK on the surviving path, never down | Pass |
| 3 | Terminated a system server (FIS) | System tools recover, app fine | Replaced in ~70 s, **0 errors** | Pass |
| 5a | Kyverno switched off (scaled to 0) | New pods refused | Kyverno removed its own webhooks: **pods allowed** | **Lesson** |
| 5b | Kyverno unreachable (real outage) | New pods refused | Refused ("failed calling webhook"), running app fine | Pass |
| 8 | Used the app's AWS identity for other things | All denied | 6 / 6 denied, metadata service and internet blocked | Pass |

![FIS experiments](../2026-12-03/screenshots/18-fis.png)

### Scenario 1: a pod crashes

![Pod crash](../2026-12-03/screenshots/41-gameday1-pod-crash.png)

### Scenario 2: spot server taken back (the most useful finding)

<div class="bug" markdown>
**Before the fix:** Karpenter packs pods tightly to save money, so **both** backend copies and the **only**
gateway landed on one spot server. When AWS took it back, Karpenter was allowed to move them all at once,
because nothing said "keep one running". Result: about 60 seconds of 503 errors.
</div>

![Spot before fix](../2026-12-03/screenshots/42-gameday2-spot-before.png)

**The fix (PR #30):**

- **PodDisruptionBudget** `maxUnavailable: 1` for the backend and the gateway: only one copy may move at a time.
- **Zone spread `DoNotSchedule`** (was `ScheduleAnyway`, only a wish): copies *must* be in different zones,
  so on different servers.
- **Gateway: 2 copies minimum** instead of 1.

Cost of the fix: one more small spot server (about $0.01 per hour).

![Spot after fix](../2026-12-03/screenshots/43-gameday2-spot-after.png)

![Fix PR](../2026-12-03/screenshots/52-github-fix-pr-30.png)

### Scenario 3: a system server dies

![System node loss](../2026-12-03/screenshots/44-gameday3-system-node.png)

### Scenario 5: the security guard (Kyverno) goes down

![Kyverno down](../2026-12-03/screenshots/45-gameday5-kyverno-down.png)

<div class="warn" markdown>
**Lesson:** "fail closed" protects you when Kyverno *crashes*, not when someone *switches it off*. Scaling
Kyverno to 0 is treated as "the admin wants it off", and it deletes its own webhooks. So anyone allowed to
scale the Kyverno deployment can silently disable every policy. **Defences:** strict RBAC on the `kyverno`
namespace, an alert on webhook deletions in the EKS audit log, and 3 replicas + a PDB in production.
</div>

### Scenario 8: a stolen pod identity

![Credential misuse](../2026-12-03/screenshots/46-gameday8-credentials.png)

<div class="why" markdown>
Three layers stopped it: **IAM least privilege** (the role can only reach its own database, cache, Bedrock and
nothing else), **IMDSv2 hop limit 1** (the server's own credentials are unreachable), and **egress NetworkPolicy +
private subnets** (no direct internet).
</div>

<div class="pagebreak"></div>

## 6. Use cases the platform handles

| Use case (who / what) | How the platform handles it | Proven? |
|---|---|---|
| Developer ships a new version | Pipeline builds, scans, signs; PR with the digest; merge = deploy | Yes (day 1 + 2) |
| Bad version shipped | `git revert` of the deploy commit; Argo CD rolls back to the previous signed digest | Design (revert = same path as deploy) |
| Someone tries an unsigned / Docker Hub / `latest` image | Kyverno refuses at admission | Yes |
| Customer places an order | App writes to Aurora with an IAM token, cache is updated | Yes |
| Lots of customers read the same list | Served from Valkey cache, database stays idle | Yes (`source: cache`) |
| No traffic at night | Aurora pauses at 0 ACU, Karpenter removes spot servers | Yes (nodes drained to 0) |
| A pod crashes | Second copy serves; Kubernetes starts a new one in seconds | Yes (8 s) |
| AWS reclaims a spot server | Karpenter replaces it; PDB keeps one copy running | Yes (after fix) |
| A system server dies | Managed node group replaces it | Yes (~70 s) |
| A pod is hacked | Can't reach AWS beyond its role, can't reach the node's keys or the internet | Yes |
| Many shops (tenants) share the AI assistant | Each tenant has its own API key; PostgreSQL row-level security keeps data apart | Code + tenants created; AI calls blocked (section 10) |
| A region goes down | Pilot-light copy in Frankfurt, Aurora Global Database | Code only |
| Costs grow | $10 budget email, spot, scale-to-zero, destroy scripts | Yes |

## 7. How the platform protects (security summary)

| Attack | Stopped by | Evidence |
|---|---|---|
| Stolen CI credentials | No keys exist; OIDC trust tied to `main` and immutable repo IDs | Phase 2 |
| Malicious or unknown image | Kyverno: our ECR only, digest only, Cosign signature | Section 4, Phase 3 |
| Privileged / root container | Pod Security "restricted" | Section 4, Phase 3 |
| Lateral movement | Istio mTLS STRICT + L4 AuthorizationPolicy + NetworkPolicy | Phase 3 |
| Password leak | No passwords: IAM tokens for Aurora and Valkey | Phase 4 |
| Node credential theft | IMDSv2 hop 1 | Scenario 8 |
| Over-privileged app | One IAM role per app (Pod Identity), least privilege | Scenario 8 |
| Unnoticed attack | GuardDuty (incl. EKS runtime), Security Hub, Config | Phase 5 |
| Web attacks | WAF managed rules + rate limit | Created; CloudFront demo pending |

<div class="pagebreak"></div>

## 8. Step by step: how to run it yourself

1. Log in to AWS with your IAM user: `aws sts get-caller-identity` must show `user/...`, never `root`.
2. Bootstrap: `cd bootstrap && terraform init && terraform plan -out=tfplan`, check the plan, then `terraform apply tfplan`.
   Move its state into S3 (copy `backend.tf.off` to `backend.tf`, `terraform init -migrate-state`).
3. For each stack in order: `scripts/tf.sh <stack> init`, `scripts/tf.sh <stack> plan`, read the plan,
   `scripts/tf.sh <stack> apply`. Order: `shared/supply-chain`, `shared/security`, `dev/network`, `dev/eks`,
   `dev/edge`, `dev/data`, `dev/observability`, `dev/platform`.
4. Check your public IP is the one in `eks/terraform.tfvars` (`public_access_cidrs`). It changes at home!
5. `aws eks update-kubeconfig --name eks-platform-dev`, then `kubectl -n argocd get applications` until all Healthy.
6. Run the pipeline (GitHub, Actions, backend-image, Run workflow), merge the deploy PR it opens.
7. Test: `kubectl -n istio-ingress port-forward svc/istio-ingress 18081:80` and `curl localhost:18081/items`.
8. When done: delete the Argo CD root app, then destroy stacks in reverse order (see section 11).

## 9. Problems we hit and how we fixed them

These are real problems from the two AWS runs. Each one is a good interview story: *symptom, root cause, fix,
lesson*.

### Run day 2 (3 Dec 2026)

| # | Symptom | Root cause | Fix | Lesson |
|---|---|---|---|---|
| 1 | Security Hub apply timed out after 3 min | Standard was still `PENDING` (just re-enabled) | Waited until `READY`, `terraform untaint` (no recreate) | Untaint instead of destroy/recreate when the real resource is fine |
| 2 | Every security plan showed 1 change | AWS adds 2 GuardDuty agent settings (EC2, ECS) | Declared them `DISABLED` in code (PR #27) | Make code match reality; drift hides real changes |
| 3 | Guard script did not see the plan summary | Terraform colours its output | `TF_CLI_ARGS=-no-color` | Automation should read plain text |
| 4 | kubectl API allow-list stale | Home IP changed (.108 to .102) | Updated the git-ignored tfvars | Check your IP on every run day |
| 5 | CloudFront 403 "account must be verified" | New AWS account restriction | AWS support case (not code) | Some limits are account-level |
| 6 | Argo CD stuck, image `MANIFEST_UNKNOWN` | Running sync pinned to an old commit with a deleted image | Terminated the stale operation; auto-sync took the new commit | Same as day 1 #11; it is a known Argo CD behaviour |
| 7 | Backend pod restarted, `OOMKilled` (137) | 2 workers use ~225 Mi, limit was 256 Mi | 256 Mi request / 512 Mi limit (PR #28) | Measure with `kubectl top` before setting limits |
| 8 | RAG upload: `Operation not allowed` | Bedrock blocked at account level (IAM said *allowed*) | Same AWS support case | Prove IAM first (`simulate-principal-policy`), then look higher |
| 9 | Spot interruption: ~60 s outage | No PDB, spread was only a preference, 1 gateway | PDBs, `DoNotSchedule`, 2 gateways (PR #30); rerun: 0 errors | "2 replicas" is not HA if both sit on one server |
| 10 | Kyverno scaled to 0 let a Docker Hub image in | Kyverno deletes its webhooks when scaled to 0 | Documented; real outage proven fail-closed | Fail-closed does not protect against an insider switching it off |
| 11 | root-dev "OutOfSync" for kyverno | Argo CD adds pre-delete finalizers for the chart hook | No impact; to be ignored in code | Not every OutOfSync is a real drift |

### Run day 1 (28 Nov 2026)

| # | Symptom | Fix |
|---|---|---|
| 1 | Scripts not executable | Exec bit recorded in Git |
| 2 | Karpenter IAM policy > 6,144 characters | `enable_inline_policy = true` |
| 3 | Aurora outputs marked sensitive | Read attributes one by one |
| 4 | Valkey rejects a password-less default user | Write-only random password, user stays off |
| 5 | `rds.force_ssl` showed a change every plan | `apply_method = pending-reboot` |
| 6 | Managed Grafana not offered in Mumbai | `grafana_enabled` switch |
| 7 | Trivy flagged a "secret" in the Anthropic SDK docs | Narrow, reviewed ignore file; a planted real key is still caught |
| 8 | node-exporter Pending ("Too many pods") | `system-node-critical` priority |
| 9 | GitHub OIDC login denied | Trust the immutable ID-based subject (stricter) |
| 10 | Cosign v3.1.4 failed its installer check | Cosign v3.1.5 |
| 11 | Argo CD sync stuck on an old revision | Terminated the stale operation |
| 12 | Deleting the root app left child apps | Finalizer added |
| 13 | gunicorn wrote to a read-only home folder | `HOME=/tmp` |

<div class="pagebreak"></div>

## 10. Honest status: what is not done yet

| Item | Status | Why / next step |
|---|---|---|
| CloudFront + WAF demo (403s for attacks) | Blocked | AWS account verification (support case open) |
| RAG: Claude answers from tenant documents | Blocked | Same account restriction on Bedrock; code and tenants are ready |
| Load test (Locust) | Waiting | It must run through CloudFront to measure the real path |
| Alert email test | Waiting | The new SNS email subscription must be confirmed first |
| Grafana dashboards | Off | Managed Grafana is not offered in Mumbai; choose another region |
| DR drill (Frankfurt) | Code only | Adds cost; planned for a later run day |
| Game day 4, 6, 7, 9, 10 | Not run | Bad deploy (shown on day 1), DB pause, cache loss, WAF, region loss |

![Bedrock blocked](../2026-12-03/screenshots/20-bedrock-blocked.png)

![Problems found](../2026-12-03/screenshots/47-errors-found.png)

## 11. Teardown and cost

At the end of run day 2 everything was destroyed at the owner's request, in reverse order: Argo CD apps first
(so load balancers and spot servers go), then chaos, platform, observability, edge, data, EKS, network,
security, supply chain, and finally bootstrap. Bootstrap protection (`prevent_destroy`, `force_destroy = false`)
was lifted only for that teardown and restored in code afterwards. KMS keys wait 7 days in "pending deletion"
(an AWS safety rule) and cost nothing while waiting.

**Cost:** about $1 to $1.5 per hour while running; run day 2 was about 3.5 hours.

## 12. Interview talking points

- "I built a Zero Trust EKS platform as a personal project and ran it on AWS twice. I can show the evidence."
- "My game day found that two replicas were not highly available: both sat on one spot node. I fixed it with
  PodDisruptionBudgets and a strict zone spread, and the rerun had zero errors."
- "I learned that Kyverno fails closed on an outage but fails open when scaled to zero, so RBAC and audit
  alerts matter as much as the policy itself."
- "No passwords anywhere: the app logs in to Aurora and Valkey with IAM tokens; CI logs in to AWS with OIDC."
- "Deploys are Git commits of a signed digest, so a rollback is a `git revert`."

## Appendix: evidence files

All raw outputs are in `docs/evidence/2026-12-03/raw/` and the screenshots in `docs/evidence/2026-12-03/screenshots/`.
Rebuild this report after any change: `scripts/build-proof-report.sh` (Word + PDF).
