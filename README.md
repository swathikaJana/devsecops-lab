# DevSecOps Hands-On Lab (100% open source)

A small Python web app with **planted vulnerabilities**. You'll find each one with a real
open-source scanner, fix it, and watch the scanner go green. Then you'll wire it all into a CI/CD pipeline
and a Kubernetes policy gate.

> ⚠️ `app/app.py`, `app/Dockerfile`, `terraform/main.tf` and `k8s/deployment-insecure.yaml` are
> **intentionally insecure**. The keys in them are fake. Never deploy them.

## What's in the lab

```
devsecops-lab/
├── app/
│   ├── app.py                  ❌ SQLi, command injection, XSS, hardcoded keys, debug mode
│   ├── app_secure.py           ✅ fixed version
│   ├── requirements.txt        ❌ old libraries with known CVEs
│   ├── requirements-secure.txt ✅ patched versions
│   ├── Dockerfile              ❌ old base image, root user, secret in ENV
│   └── Dockerfile.secure       ✅ slim image, non-root, healthcheck
├── terraform/
│   ├── main.tf                 ❌ public S3, SSH open to world, IMDSv1, IAM "*"
│   └── main_secure.tf.example  ✅ fixed version
├── k8s/
│   ├── deployment-insecure.yaml ❌ privileged, root, :latest, plain-text secret
│   └── deployment-secure.yaml   ✅ hardened + default-deny NetworkPolicy
├── policies/kyverno-policies.yaml   Policy-as-code admission gate
├── .github/workflows/devsecops.yml  Full CI pipeline (6 stages)
├── .pre-commit-config.yaml          Laptop-side secret + code checks
└── .gitleaks.toml                   Gitleaks config / allowlist
```

## The pipeline you are building

```
 Developer laptop        CI pipeline (GitHub Actions)                          Kubernetes
┌──────────────┐   ┌──────────────────────────────────────────────────┐   ┌──────────────────┐
│ pre-commit   │   │ 1 Secrets  2 SAST     3 SCA      4 IaC            │   │ Kyverno admission│
│  Gitleaks    │──▶│  Gitleaks   Semgrep    Trivy fs   Checkov         │──▶│  blocks root,    │
│  Bandit      │   │             Bandit     pip-audit  Trivy config    │   │  privileged,     │
└──────────────┘   │ 5 Build → Trivy image → SBOM (Syft) → Sign(Cosign)│   │  :latest         │
                   │ 6 DAST: OWASP ZAP against the running container   │   │ Runtime: Falco   │
                   └──────────────────────────────────────────────────┘   └──────────────────┘
```

---

## Step 0: Install the tools (macOS, Homebrew)

```bash
brew install gitleaks trivy semgrep syft grype cosign checkov kind kubectl helm
```

```bash
pip3 install bandit pip-audit pre-commit
```

Docker is needed for steps 5–9. Docker Desktop works, or the free alternative:

```bash
brew install colima docker && colima start --cpu 4 --memory 6
```

Then `cd` into the `devsecops-lab` folder for every step below.

---

## Step 1: Secrets scanning (Gitleaks)

**Concept:** Find passwords and API keys *before* they reach Git. Once a secret is pushed it lives in
history forever, so the only fix is to **revoke and rotate** it.

```bash
gitleaks dir . -v
```

**Expected:** it finds the fake `AKIA...` AWS key in `app/app.py` (rule `aws-access-token`).

Now see why Git history matters:

```bash
git init -q && git add . && git commit -qm "initial commit"
```

```bash
gitleaks git . -v
```

Delete the key from `app.py` and commit again. **Gitleaks still finds it**, in the old commit.
That's why the real-world response is: *revoke the key in AWS first*, then clean history
(`git filter-repo`), then add a pre-commit hook so it can't happen again.

**Fix pattern:** read secrets from the environment, injected by Vault / AWS Secrets Manager / K8s Secret
(see `app_secure.py` line 14).

---

## Step 2: SAST, scanning your own code (Semgrep + Bandit)

**Concept:** Read the source code and find dangerous patterns, without running it.

```bash
semgrep scan --config p/python --config p/owasp-top-ten app/app.py
```

```bash
bandit -ll app/app.py
```

**Expected Bandit output (verified):**
```
B608 MEDIUM line 27: Possible SQL injection vector through string-based query construction.
B602 HIGH   line 36: subprocess call with shell=True identified, security issue.
B201 HIGH   line 49: A Flask app appears to be run with debug=True ... arbitrary code.
B104 MEDIUM line 49: Possible binding to all interfaces.
```

Now scan the fixed file. It comes back clean:

```bash
bandit -ll app/app_secure.py
```

**Exercise:** open `app.py` and `app_secure.py` side by side and explain each fix out loud:

| Bug | Vulnerable | Fixed |
|---|---|---|
| SQL injection | `"... name = '" + name + "'"` | `execute("... name = ?", (name,))` |
| Command injection | `check_output("ping " + host, shell=True)` | validate IP + `["ping", "-c", "1", host]`, no shell |
| XSS | `"<h1>Hello " + name` | `escape(name)` |
| Debug mode | `debug=True, host="0.0.0.0"` | `debug=False`, gunicorn in the container |

**Try the SQL injection yourself** (optional):

```bash
pip3 install flask && cd app && python3 app.py
```

In another terminal: `curl "http://127.0.0.1:5000/user?name=x' OR '1'='1"` returns every user.

---

## Step 3: SCA, scanning your dependencies (Trivy + pip-audit)

**Concept:** Most of your code is other people's libraries. SCA checks them against CVE databases.
This is what found **Log4Shell** for the teams that had it running.

```bash
trivy fs --scanners vuln app/
```

```bash
pip-audit -r app/requirements.txt
```

**Expected:** dozens of CVEs in old `flask`, `requests`, `jinja2`, `werkzeug`, `pyyaml`, `urllib3`.
Note that `urllib3` and `idna` aren't in requirements.txt. They are **transitive** dependencies
(dependencies of `requests`). That's a classic interview point.

Fixed versions come back clean:

```bash
pip-audit -r app/requirements-secure.txt
```

**Real-life lesson (this actually happened while building the lab):** the "secure" file first pinned
`werkzeug==3.1.3`, and pip-audit reported new CVEs fixed in `3.1.9`. Dependencies that are secure today
won't be secure next month. That's why you **scan continuously** (Dependabot/Renovate PRs + nightly
scans), not once.

---

## Step 4: IaC scanning (Checkov + Trivy config)

**Concept:** Catch cloud misconfigurations in Terraform **before** `terraform apply`.
No AWS account needed: the scanner only reads files.

```bash
checkov -d terraform --compact
```

**Expected: 25 failed checks (verified)**, including:
```
CKV_AWS_24  Ensure no security groups allow ingress from 0.0.0.0:0 to port 22
CKV_AWS_79  Ensure Instance Metadata Service Version 1 is not enabled   ← Capital One attack path
CKV_AWS_20  S3 Bucket has an ACL defined which allows public READ access
CKV_AWS_62  Ensure IAM policies that allow full "*-*" administrative privileges are not created
CKV_AWS_8   Ensure ... EBS is securely encrypted
```

Same idea with a second tool, which also covers the Dockerfile and K8s manifests:

```bash
trivy config .
```

**Exercise:** copy `main_secure.tf.example` to `/tmp/tf/main.tf` and run `checkov -d /tmp/tf`.
Most checks now pass. Read the ones still failing and decide: *fix it, or accept the risk with a documented
skip?* For example, cross-region replication on a demo bucket isn't worth the cost. Suppress inline:
```hcl
#checkov:skip=CKV_AWS_144:Demo bucket, replication not required (approved by security, JIRA-123)
```
That decision, with a written reason, is the **senior-level** skill.

---

## Step 5: Container image scanning (Trivy)

**Concept:** Your image contains a whole OS. An old base image brings hundreds of OS-level CVEs.

```bash
docker build -t demo-app:insecure -f app/Dockerfile app/
```

```bash
docker build -t demo-app:secure -f app/Dockerfile.secure app/
```

```bash
trivy image --severity HIGH,CRITICAL demo-app:insecure
```

```bash
trivy image --severity HIGH,CRITICAL demo-app:secure
```

**Compare the totals.** The `python:3.7` full image (end-of-life) has hundreds of findings. The
`python:3.12-slim` one has very few. Also:

```bash
docker history demo-app:insecure --no-trunc | grep DB_PASSWORD
```

The password is visible in the image metadata. Anyone who can pull the image can read it.

Dockerfile best-practice scan (**verified: insecure fails 2 checks, secure passes all 48**):

```bash
checkov -f app/Dockerfile
```

```bash
checkov -f app/Dockerfile.secure
```

**How to gate in CI:** fail only on `CRITICAL,HIGH` with `--ignore-unfixed`. Blocking on vulns that have no
fix yet just frustrates developers.

```bash
trivy image --severity CRITICAL,HIGH --ignore-unfixed --exit-code 1 demo-app:secure; echo "exit code: $?"
```

---

## Step 6: SBOM, the software "ingredients label" (Syft + Grype)

**Concept:** An SBOM lists every package in your image. When the next Log4Shell happens you search
SBOMs in minutes instead of rescanning everything.

```bash
syft demo-app:secure -o cyclonedx-json > sbom.cdx.json
```

```bash
syft demo-app:secure -o table | head -30
```

Scan the SBOM itself, without the image:

```bash
grype sbom:sbom.cdx.json
```

"Are we affected by a vulnerable package?" answered in one second:

```bash
grep -o '"name":"werkzeug"[^}]*' sbom.cdx.json
```

---

## Step 7: Image signing (Cosign / Sigstore)

**Concept:** Prove that the image running in prod is *exactly* the one your pipeline built.
This is the defence against SolarWinds-style supply-chain tampering.

Start a local registry and push the image:

```bash
docker run -d -p 5001:5000 --name registry registry:2
```

```bash
docker tag demo-app:secure localhost:5001/demo-app:1.0.0 && docker push localhost:5001/demo-app:1.0.0
```

Create a key pair (it asks for a password, which protects the private key):

```bash
cosign generate-key-pair
```

Sign, then verify:

```bash
cosign sign --key cosign.key --tlog-upload=false localhost:5001/demo-app:1.0.0
```

```bash
cosign verify --key cosign.pub --insecure-ignore-tlog localhost:5001/demo-app:1.0.0
```

Now rebuild and push a *different* image under the same tag, then run `verify` again. **It fails.**
That's the point.

> In CI (see the workflow file) we use **keyless signing**: GitHub's OIDC identity signs the image,
> so there is no private key to leak. Say that in the interview.

---

## Step 8: DAST, attacking the running app (OWASP ZAP)

**Concept:** SAST reads code. DAST attacks the live app from outside, like a real attacker. It finds
things SAST can't, like missing security headers or server misconfiguration.

```bash
docker run -d -p 5000:5000 --name vuln demo-app:insecure
```

```bash
docker run --rm -t zaproxy/zap-stable zap-baseline.py -t "http://host.docker.internal:5000/hello?name=test"
```

**Expected:** warnings such as missing `Content-Security-Policy`, missing `X-Content-Type-Options`, and
the Werkzeug debugger exposure. Baseline is a *passive* scan, safe for any environment you own.
`zap-full-scan.py` actively attacks. Only run it against staging that you own.

Clean up:

```bash
docker rm -f vuln
```

---

## Step 9: Policy as code in Kubernetes (kind + Kyverno)

**Concept:** Even if someone skips the pipeline and runs `kubectl apply` by hand, the cluster itself
refuses insecure workloads.

Create a local cluster and install Kyverno:

```bash
kind create cluster --name devsecops
```

```bash
helm repo add kyverno https://kyverno.github.io/kyverno/ && helm repo update
```

```bash
helm install kyverno kyverno/kyverno -n kyverno --create-namespace --wait
```

Apply the policies:

```bash
kubectl apply -f policies/kyverno-policies.yaml
```

Try to deploy the insecure app:

```bash
kubectl apply -f k8s/deployment-insecure.yaml
```

**Expected: BLOCKED**, with messages like *"Privileged containers are not allowed"* and
*"Using ':latest' is not allowed"*.

Now the secure one. Load the image into kind and create the secret first:

```bash
docker tag demo-app:secure demo-app:1.0.0 && kind load docker-image demo-app:1.0.0 --name devsecops
```

```bash
kubectl create secret generic demo-app-secrets --from-literal=db-password='change-me'
```

```bash
kubectl apply -f k8s/deployment-secure.yaml && kubectl get pods
```

It's admitted. (Change `imagePullPolicy` to `IfNotPresent` if the pod shows `ErrImagePull`,
because a kind-loaded image isn't in any registry.)

Checkov on the manifests (**verified: insecure fails 20 checks, secure fails 3**):

```bash
checkov -f k8s/deployment-secure.yaml --compact
```

The 3 remaining findings are a good discussion exercise: use a dedicated namespace, pin the image by
`@sha256` digest, and mount secrets as files instead of env vars.

**Optional, runtime security with Falco:**

```bash
helm repo add falcosecurity https://falcosecurity.github.io/charts && helm install falco falcosecurity/falco -n falco --create-namespace --set driver.kind=modern_ebpf --wait
```

```bash
kubectl exec -it deploy/demo-app -- sh -c "cat /etc/shadow"
```

```bash
kubectl logs -n falco -l app.kubernetes.io/name=falco | grep -i shadow
```

Falco alerts on the shell and the sensitive file read. That's "shift right" monitoring.

Clean up:

```bash
kind delete cluster --name devsecops
```

---

## Step 10: Shift left to the laptop (pre-commit)

```bash
pre-commit install
```

```bash
echo 'TOKEN = "ghp_aB3dE5fG7hI9jK1lM3nO5pQ7rS9tU1vW3xY5"' > leak.py && git add leak.py && git commit -m "oops"
```

**The commit is rejected** before the secret ever leaves your machine. Remove it:

```bash
git reset -q leak.py && rm leak.py
```

---

## Step 11: Put it all in CI (GitHub Actions)

1. Create an **empty** GitHub repo (public repos get free Actions minutes and the Security tab).
2. Push:
   ```bash
   git remote add origin https://github.com/<you>/devsecops-lab.git && git push -u origin main
   ```
3. Open the **Actions** tab. Read `.github/workflows/devsecops.yml` while it runs.

**Expected first run:** secrets scan, SAST, SCA and IaC **fail**, because the vulnerable files are still
in the repo. That's the pipeline doing its job. The build stage never runs because it `needs:` all the
security gates.

**Exercise ("make the pipeline green"):** fix things the way a real team would:
- Replace `app.py` with `app_secure.py` and `requirements.txt` with `requirements-secure.txt`.
- Delete or fix the insecure Terraform/K8s/Dockerfile, or add documented skips.
- Rotate the "leaked" key (in real life) and add it to `.gitleaks.toml` only once it's dead.

Results also appear under **Security → Code scanning** thanks to the SARIF upload.

> Production tip: pin third-party actions to a full commit SHA (`uses: actions/checkout@<sha>`)
> instead of a tag. That's what stops a Codecov-style CI supply-chain attack.

---

## How to talk about this lab in the interview

Turn it into a STAR story with numbers:

> "I built a reference DevSecOps pipeline: Gitleaks pre-commit and in CI, Semgrep and Bandit for SAST,
> Trivy and pip-audit for SCA, Checkov for Terraform and Kubernetes, Trivy image scanning with SBOMs from
> Syft, keyless Cosign signing, ZAP baseline DAST, and Kyverno enforcing signed, non-root, pinned images
> at admission. To keep developers on board I gated only on Critical/High with a fix available, ran
> report-only for two weeks first, and pushed findings to the GitHub Security tab instead of a separate
> portal."

**Questions this lab prepares you for:**
- *Why both SAST and DAST?* Different blind spots: code patterns vs runtime/config behaviour.
- *Why scan the image if you already scanned requirements.txt?* The OS packages in the base image.
- *Secret leaked to GitHub, what now?* Revoke → check usage (CloudTrail) → rotate → clean history → pre-commit.
- *Why sign images?* Integrity and provenance; admission checks only accept your pipeline's images.
- *Someone bypasses CI with kubectl.* Admission control (Kyverno/OPA Gatekeeper) is the last gate.
- *Too many findings, devs are angry.* Severity + fixability gating, baselines, tuning, security champions.

## Tool cheat sheet: open source vs enterprise

| Stage | Open source (this lab) | Enterprise equivalent | Command (open source) |
|---|---|---|---|
| Secrets | Gitleaks, TruffleHog | GitHub Advanced Security secret scanning + push protection, GitGuardian, Snyk | `gitleaks git .` |
| Secrets storage | Vault (community) | HashiCorp Vault Enterprise, AWS Secrets Manager, Azure Key Vault, CyberArk Conjur | – |
| SAST | Semgrep / Bandit / SonarQube Community | Checkmarx One, Veracode, Fortify (OpenText), Snyk Code, GitHub CodeQL (GHAS), SonarQube Enterprise, Semgrep AppSec Platform | `semgrep scan --config p/python .` / `bandit -r . -ll` |
| SCA | Trivy / pip-audit / OWASP Dependency-Check / Dependabot | Snyk Open Source, Black Duck, Mend (WhiteSource), JFrog Xray, Sonatype Nexus Lifecycle | `trivy fs .` / `pip-audit -r requirements.txt` |
| IaC | Checkov / Trivy / KICS | Prisma Cloud (Bridgecrew), Wiz Code, Snyk IaC, Checkmarx KICS Enterprise, Terraform Cloud + Sentinel | `checkov -d .` / `trivy config .` |
| Image | Trivy / Grype | Prisma Cloud Compute (Twistlock), Aqua Security, Sysdig Secure, Wiz, Snyk Container, JFrog Xray, Amazon Inspector (ECR), Microsoft Defender for Containers | `trivy image --severity CRITICAL,HIGH --ignore-unfixed img:tag` |
| SBOM | Syft / Grype / Dependency-Track | Anchore Enterprise, Black Duck, JFrog Xray, Snyk, Sonatype | `syft img:tag -o cyclonedx-json` / `grype sbom:file.json` |
| Signing | Cosign (Sigstore) | Notation + AWS Signer / Azure Key Vault, Docker Content Trust, Venafi CodeSign, JFrog signed pipelines | `cosign sign` / `cosign verify` |
| DAST | OWASP ZAP | Burp Suite Enterprise, Invicti (Netsparker), Rapid7 InsightAppSec, Qualys WAS, Veracode DAST, StackHawk | `zap-baseline.py -t URL` |
| Admission / policy | Kyverno / OPA Gatekeeper | Styra DAS (enterprise OPA), Nirmata (enterprise Kyverno), Prisma Cloud, Aqua, Sysdig admission controllers | `kubectl apply -f policy.yaml` |
| Runtime | Falco | Sysdig Secure (built on Falco), Aqua, Prisma Cloud Compute, CrowdStrike Falcon Cloud Security, Wiz Defend, Microsoft Defender for Containers | `helm install falco falcosecurity/falco` |
| Cloud posture (CSPM) | Prowler, ScoutSuite, Steampipe | Wiz, Prisma Cloud, Orca, Microsoft Defender for Cloud, AWS Security Hub, Google Security Command Center | `prowler aws` |
| CI/CD | GitHub Actions / GitLab CE / Jenkins | GitHub Enterprise, GitLab Ultimate, CloudBees CI, Azure DevOps, Harness | – |
| Artifact registry | Harbor, Nexus OSS | JFrog Artifactory, Sonatype Nexus Repository Pro, AWS ECR, Azure ACR, Google Artifact Registry | – |
| Vuln management (ASPM) | DefectDojo | Snyk AppRisk, ArmorCode, Apiiro, Cycode, Jira + ServiceNow VR | – |
| SIEM / logs | Wazuh, ELK (OpenSearch) | Splunk, Microsoft Sentinel, Google SecOps (Chronicle), IBM QRadar, Elastic Security | – |

### How to explain open source vs enterprise in an interview

> "The concepts are the same at every stage: secrets, SAST, SCA, IaC, image, SBOM, signing, DAST,
> admission and runtime. Open-source tools are great for proving the pipeline and for smaller teams.
> At enterprise scale we pay for four things: **one dashboard across thousands of repos**,
> **de-duplication and prioritisation by reachability and exposure**, **compliance reporting**
> (SOC 2, PCI-DSS, ISO 27001 evidence) and **vendor support with SLAs**. For example, I'd use Trivy
> in the pipeline but feed results into Wiz or Prisma so a CVE in a container that's internet-facing
> *and* has an over-privileged IAM role is ranked above the same CVE in an internal batch job."

**Common real-world mixes worth mentioning:**
- **GitHub-centric shop:** GitHub Advanced Security (CodeQL + secret scanning + Dependabot) + Wiz + Sentinel/Splunk.
- **Azure shop:** Azure DevOps + GitHub Advanced Security for Azure DevOps + Microsoft Defender for Cloud + Sentinel.
- **AWS shop:** CodePipeline or GitHub Actions + Amazon Inspector + ECR scanning + Security Hub + GuardDuty.
- **Regulated (banking/healthcare):** Checkmarx or Veracode (SAST) + Black Duck (SCA, licence compliance) + Prisma Cloud + Artifactory + Splunk.

**Trade-offs to state** (this is what shows seniority):
- Enterprise suites (Prisma, Wiz, Snyk) give one platform but risk vendor lock-in and high per-developer cost.
- Best-of-breed tools give better depth per stage but mean more integration work → an ASPM layer (ArmorCode, DefectDojo) is needed to de-duplicate.
- Open source has no licence cost but you own upgrades, tuning, scaling and support.
