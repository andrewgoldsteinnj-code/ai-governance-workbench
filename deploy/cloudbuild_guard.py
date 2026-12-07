"""Checks a Cloud Run service before and after the pipeline deploys to it (DECISIONS D8).

Reads `gcloud run services describe --format=json` and `get-iam-policy --format=json` output.
Exits 1 with the reasons if the service is open to the internet, is not in googleiam mode,
has no allowlist or can run more than one instance. Standard library only.
"""
import json
import sys

PUBLIC = {"allUsers", "allAuthenticatedUsers"}


def problems(service, policy):
    found = []
    for binding in policy.get("bindings") or []:
        public = PUBLIC.intersection(binding.get("members") or [])
        if public:
            found.append(f"IAM gives {binding.get('role')} to {', '.join(sorted(public))}")
    notes = (service.get("metadata") or {}).get("annotations") or {}
    if str(notes.get("run.googleapis.com/invoker-iam-disabled", "")).lower() == "true":
        found.append("the Invoker check is turned off (anyone can call the URL)")
    template = (service.get("spec") or {}).get("template") or {}
    containers = (template.get("spec") or {}).get("containers") or [{}]
    env = {e.get("name"): e.get("value", "") for e in containers[0].get("env") or []}
    if env.get("WORKBENCH_AUTH") != "googleiam":
        found.append(f"WORKBENCH_AUTH is {env.get('WORKBENCH_AUTH')!r}, not 'googleiam'")
    if "@" not in env.get("WORKBENCH_ALLOWED_USERS", ""):
        found.append("WORKBENCH_ALLOWED_USERS is empty")
    scale = ((template.get("metadata") or {}).get("annotations") or {}).get("autoscaling.knative.dev/maxScale")
    if scale != "1":
        found.append(f"max instances is {scale!r}, not '1'")
    return found


def main(argv):
    with open(argv[1]) as f:
        service = json.load(f)
    with open(argv[2]) as f:
        policy = json.load(f)
    found = problems(service, policy)
    for p in found:
        print(f"GUARD: {p}", file=sys.stderr)
    if found:
        print("GUARD: refusing. Fix the service by hand or record a new decision first.", file=sys.stderr)
        return 1
    print("GUARD: service is private, in googleiam mode, with an allowlist and at most 1 instance.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
