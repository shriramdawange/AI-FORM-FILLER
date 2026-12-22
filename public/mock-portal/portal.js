const form = document.getElementById("app");
const steps = [...form.querySelectorAll("fieldset")];
let step = 0;
const show = (n) => { steps[step].hidden = true; steps[(step = n)].hidden = false; };

form.addEventListener("click", (e) => {
  if (e.target.matches(".next")) {
    const bad = [...steps[step].querySelectorAll("input, select")].find((el) => !el.checkValidity());
    if (bad) bad.reportValidity();
    else show(step + 1);
  }
  if (e.target.matches(".back")) show(step - 1);
});

// Dependent dropdown that loads late, like real portals.
const TALUKAS = { Pune: ["Haveli", "Baramati", "Mulshi"], Nashik: ["Niphad", "Sinnar"], Nagpur: ["Hingna", "Kamptee"] };
document.getElementById("districtSel")?.addEventListener("change", (e) => {
  const taluka = document.getElementById("talukaSel");
  taluka.disabled = true;
  taluka.length = 1;
  const names = TALUKAS[e.target.selectedOptions[0].text] || [];
  setTimeout(() => {
    names.forEach((name, i) => taluka.add(new Option(name, `t${i}`)));
    taluka.disabled = !names.length;
  }, 500);
});

form.addEventListener("submit", (e) => {
  e.preventDefault(); // practice only: nothing is transmitted
  if (!form.checkValidity()) return;
  form.hidden = true;
  document.getElementById("done").hidden = false;
});
