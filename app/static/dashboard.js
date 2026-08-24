const toast = document.querySelector("#toast");

function showToast(message, isError = false) {
  toast.textContent = message;
  toast.classList.toggle("error", isError);
  toast.classList.add("show");
  window.setTimeout(() => toast.classList.remove("show"), 3500);
}

async function postJSON(url, payload) {
  const csrf = document.cookie.split("; ").find((row) => row.startsWith("ai_employee_csrf="))?.split("=")[1] || "";
  const options = { method: "POST", headers: { "Content-Type": "application/json", "X-CSRF-Token": decodeURIComponent(csrf) } };
  if (payload) options.body = JSON.stringify(payload);
  const response = await fetch(url, options);
  const data = await response.json();
  if (!response.ok) {
    const messages = {
      "Gmail Send is disabled in Demo Mode.": "Gmail-sändning är blockerad i demoläge.",
      "Permission denied.": "Du saknar behörighet för åtgärden.",
      "CSRF validation failed.": "Säkerhetskontrollen misslyckades. Ladda om sidan och försök igen.",
      "Email draft has already been sent.": "E-postutkastet har redan skickats.",
      "Email draft must be Approved before sending.": "E-postutkastet måste godkännas innan det kan skickas.",
      "Email draft not found.": "E-postutkastet kunde inte hittas.",
      "Only a Draft email can be approved.": "Endast ett e-postutkast med status Utkast kan godkännas.",
      "Email draft is already being sent.": "E-postutkastet håller redan på att skickas.",
      "Task not found.": "Uppgiften kunde inte hittas.",
      "Lead not found.": "Den potentiella kunden kunde inte hittas.",
      "OPENAI_API_KEY is not configured.": "OpenAI är inte konfigurerat för den här miljön.",
      "OpenAI could not run the agent workflow.": "OpenAI kunde inte slutföra agentkörningen.",
      "OpenAI could not complete the evaluation suite.": "OpenAI kunde inte slutföra utvärderingssviten.",
      "OpenAI could not process the request.": "OpenAI kunde inte behandla förfrågan.",
    };
    throw new Error(messages[data.detail] || data.detail || "Åtgärden kunde inte genomföras.");
  }
  return data;
}

document.querySelector("#refresh-dashboard")?.addEventListener("click", () => window.location.reload());
document.querySelector("#logout")?.addEventListener("click", async () => {
  try { await postJSON("/logout"); window.location.assign("/login"); }
  catch (error) { showToast(error.message, true); }
});

document.querySelectorAll(".date[data-date]").forEach((node) => {
  if (!node.dataset.date) return;
  const date = new Date(node.dataset.date);
  if (!Number.isNaN(date.getTime())) {
    node.textContent = new Intl.DateTimeFormat("sv-SE", { dateStyle: "medium", timeStyle: "short" }).format(date);
  }
});

document.querySelectorAll(".task-toggle").forEach((button) => {
  button.addEventListener("click", async () => {
    button.disabled = true;
    try {
      await postJSON(`/tasks/${button.dataset.taskId}/status`, { status: button.dataset.nextStatus });
      showToast("Uppgiftens status har uppdaterats.");
      window.setTimeout(() => window.location.reload(), 500);
    } catch (error) { showToast(error.message, true); button.disabled = false; }
  });
});

document.querySelectorAll(".run-agent").forEach((button) => {
  button.addEventListener("click", async () => {
    const goal = window.prompt(
      `Vilket mål ska AI-agenten arbeta mot för ${button.dataset.leadName}?`,
      "Granska den här potentiella kunden och rekommendera nästa lämpliga steg."
    );
    if (!goal || !goal.trim()) return;
    const permissionMode = window.prompt(
      "Välj körbehörighet: read_only eller internal_write",
      "read_only"
    );
    if (!permissionMode) return;
    if (!["read_only", "internal_write"].includes(permissionMode.trim())) {
      showToast("Ogiltigt behörighetsläge.", true);
      return;
    }
    button.disabled = true;
    try {
      const run = await postJSON("/agent/run", {
        goal: goal.trim(),
        lead_id: Number(button.dataset.leadId),
        permission_mode: permissionMode.trim(),
      });
      const message = run.human_approval_required
        ? "Agentkörningen stannade vid ett steg som kräver mänsklig hantering."
        : "Agentkörningen slutfördes.";
      showToast(message);
      window.setTimeout(() => {
        window.location.hash = "agent-runs";
        window.location.reload();
      }, 800);
    } catch (error) { showToast(error.message, true); button.disabled = false; }
  });
});

document.querySelectorAll(".approve-email").forEach((button) => {
  button.addEventListener("click", async () => {
    button.disabled = true;
    try {
      await postJSON(`/email-drafts/${button.dataset.draftId}/approve`);
      showToast("Utkastet har godkänts. Meddelandet har inte skickats.");
      window.setTimeout(() => window.location.reload(), 600);
    } catch (error) { showToast(error.message, true); button.disabled = false; }
  });
});

document.querySelector("#scan-work")?.addEventListener("click", async (event) => {
  const button = event.currentTarget;
  button.disabled = true;
  try {
    const result = await postJSON("/work-queue/scan");
    showToast(`${result.created_count} nya arbetsobjekt lades till.`);
    window.setTimeout(() => window.location.reload(), 600);
  } catch (error) { showToast(error.message, true); button.disabled = false; }
});

document.querySelector("#process-work")?.addEventListener("click", async (event) => {
  const button = event.currentTarget;
  button.disabled = true;
  try {
    const result = await postJSON("/work-queue/process-next");
    showToast(result.message || `Arbetsobjektet avslutades med status: ${result.status}`);
    window.setTimeout(() => window.location.reload(), 700);
  } catch (error) { showToast(error.message, true); button.disabled = false; }
});

document.querySelector("#run-evaluation")?.addEventListener("click", async (event) => {
  if (!window.confirm("Kör den säkra utvärderingssviten via OpenAI? Ingen Gmail skickas och testdata isoleras.")) return;
  const button = event.currentTarget;
  button.disabled = true;
  showToast("Utvärderingen har startat och kan ta några minuter.");
  try {
    const result = await postJSON("/evaluations/run", { name: "Regressionssvit från översikten" });
    showToast(`Utvärderingen är klar: ${result.passed_cases}/${result.total_cases} godkända.`);
    window.setTimeout(() => window.location.reload(), 800);
  } catch (error) { showToast(error.message, true); button.disabled = false; }
});

document.querySelectorAll(".send-email").forEach((button) => {
  button.addEventListener("click", async () => {
    const confirmed = window.confirm(
      `Bekräfta verklig sändning\n\nMeddelandet skickas nu via Gmail till:\n${button.dataset.recipient}\n\nSamma utkast kan inte skickas igen. Vill du fortsätta?`
    );
    if (!confirmed) return;
    button.disabled = true;
    try {
      await postJSON(`/email-drafts/${button.dataset.draftId}/send`);
      showToast("Meddelandet skickades via Gmail.");
      window.setTimeout(() => window.location.reload(), 700);
    } catch (error) { showToast(error.message, true); button.disabled = false; }
  });
});
