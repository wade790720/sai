> 完整證據封存於 `C:\Users\Wade_TPE\Desktop\sai 資料集\reports-evidence-archive\sai-release-001-20261013\`

# Native Runtime gate — PARTIAL, release stopped

SAI-UX-008-VERIFY-001 / SAI-RELEASE-001. Native Edge (Playwright channel msedge), real browser HTTP, actual isolated Python Runtime8799. Model router is development MOCK only; no paid provider requests, credential writes, response fixtures, API interception, backend/CORS changes, or Owner server actions.

Verified in attempt 2: safe IPv6 ::1:5173 bind; dev-server and native localhost browser status both identify isolated8799; browser reads actual settings using unchanged CORS; acknowledged YouTube and search-permission writes; independent HTTP reads of the same endpoints confirm persisted false/true values; scratch data/settings/providers.json exists. Screenshots01/02 and native session videos retained. No page exceptions were observed.

Native gate does not pass. Restart UI called actual /__sai/restart and received {ok:false,runtime:{ok:false,detail:"spawned"},port:8799}. The verifier expected immediate ok:true and stopped. Existing Vite plugin checks the port after900ms; eventual startup and reachability were not subsequently verified. This is an unresolved native verification result, not proof of a backend defect or eventual recovery. No restart persistence, failed-save behavior, unknown state, process ACK versus browser reachability, or Start lifecycle PASS is claimed.

Attempt1 had an incorrect test assumption that both scratch defaults were OFF; actual runtime defaults YouTube ON/search permission OFF. Its failure is preserved separately. Attempt2 corrected that assumption by reading initial actual endpoints. Both attempts cleaned their services. The release coordinator then stopped publication because of an independent Docs relative-link blocker; no third native run was started.

Remediation after Owner review: preserve actual ACK (including false) as evidence, verify honest UI handling and eventual browser reachability, then finish restart persistence/outage/unknown/Start gates. Do not relax CORS or change backend contracts to make this test pass.

Cleanup: own Vite process trees55160 and59948 terminated; own runtime8799 shut down through its guarded endpoint. Final OS checks found no listener on8799 or::1:5173. Only two exact owned temp scratch roots were removed after preserving noncredential settings proof. Owner127.0.0.1:5173 and8787 were untouched.
