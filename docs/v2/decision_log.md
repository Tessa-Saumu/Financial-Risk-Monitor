# V2 decision log

| Date | Issue | Decision | Reason |
|---|---|---|---|
| 2026-12-25 | All | Stack each issue branch on the previous one; every PR targets the branch below it | Issues depend on each other and nothing is merged to main during the build |
| 2026-12-25 | #16 | First release is USD, long-only and fully invested | FX and borrowing are not modelled |
| 2026-12-25 | #16 | Keep signed VaR and CVaR; use positive losses only for policy and score | Preserves the V1 convention from PR #10 |
| 2026-12-25 | #16 | Score uses fixed reference values instead of history-fitted scaling | Old scores stay unchanged and scenarios are comparable |
| 2026-12-25 | #16 | 252-interval window with a 126 minimum | One trading year; half a year is the least accepted for a 5% tail |
