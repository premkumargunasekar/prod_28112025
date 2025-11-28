# 17112025 — Production-ready IPAM + GCP Subnet Provisioning

This repo provides an automated IPAM + GCP subnet provisioning flow using Ansible + a safe allocator script.

## Key production changes applied in this rewrite
- Role-based structure: `roles/ipam`
- Playbook runs on the control node (`hosts: localhost`) and performs serial provisioning to reduce collisions
- `calc_next_subnet.py` uses file locking (fcntl) and attempts to use the Google Cloud API (google-cloud-compute). Falls back to `gcloud` CLI if library unavailable.
- CSV reservation is atomic (append under exclusive lock) and the script writes header if missing.
- Playbook validates input and enforces max subnets per run
- Service account is read from environment `GCP_SA_FILE`. DO NOT commit SA JSON to repo.
- On GCP failure, reservation is rolled back (best-effort)
- Audit lines appended to `/var/log/ipam_provisioning.log` (ensure log path and permissions in production)

## What's required on the control node / CI runner
1. Ansible installed with `google.cloud` collection:
   ```bash
   ansible-galaxy collection install -r requirements.yml
   ```
2. Python libs for allocator script:
   ```bash
   pip install google-cloud-compute
   ```
   (or ensure your execution environment includes it)
3. Provide credentials securely:
   - Export `GCP_SA_FILE` to point to service account JSON, or use secret injection in CI. Export `GCP_PROJECT` as well.
   ```bash
   export GCP_SA_FILE=/path/to/sa.json
   export GCP_PROJECT=your-project-id
   export GOOGLE_APPLICATION_CREDENTIALS=$GCP_SA_FILE
   ```
4. Run playbook:
   ```bash
   ansible-playbook gcp_subnet_multi.yml -e "@example_subnets.yml"
   ```

## Notes & future improvements
- Consider using a database or dedicated IPAM product (e.g., NetBox) for large-scale deployments.
- Add unit tests for `calc_next_subnet.py` and Molecule tests for roles.
- Consider central logging and monitoring for audit trails.
