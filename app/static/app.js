/* Minimal progressive enhancement for form submission feedback */
document.addEventListener("submit", (event) => {
  const form = event.target;
  if (!(form instanceof HTMLFormElement)) {
    return;
  }
  const submitter = event.submitter;
  if (submitter instanceof HTMLButtonElement) {
    submitter.classList.add("is-busy");
  }
});

