document.querySelector("#login-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const form = new FormData(event.currentTarget);
  const error = document.querySelector("#login-error");
  error.textContent = "";
  const response = await fetch("/login", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ email: form.get("email"), password: form.get("password") }) });
  if (response.ok) window.location.assign("/dashboard");
  else error.textContent = response.status === 429 ? "För många försök. Försök igen senare." : "Felaktig e-postadress eller lösenord.";
});
