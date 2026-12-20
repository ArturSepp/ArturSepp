"use strict";

const filters = document.querySelector("#filters");
const query = filters.querySelector("input");
const year = filters.querySelector("select");
const statuses = [...filters.querySelectorAll("[data-status]")];
const topics = [...filters.querySelectorAll("[data-topic]")];
const feedback = document.querySelector(".feedback");
const output = feedback.querySelector("output");
const normalize = text => text.normalize("NFD").replace(/\p{M}/gu, "")
  .toLowerCase().replace(/[–—-]/g, " ").replace(/\s+/g, " ").trim();

const groups = [...document.querySelectorAll(".group")];
const papers = [...document.querySelectorAll("article")].map(element => ({
  element,
  status: element.closest(".group").id,
  topics: element.dataset.topics.split(" "),
  aliases: element.dataset.aliases.split(" ").filter(Boolean),
  text: normalize(element.dataset.search)
}));

let status = "all";
let topic = "all";

function updateButtons(buttons, selected, matches) {
  for (const button of buttons) {
    const value = button.dataset.status || button.dataset.topic;
    button.setAttribute("aria-pressed", String(value === selected));
    button.querySelector("span").textContent = matches(value);
  }
}

function filter() {
  const terms = normalize(query.value).trim().split(" ");
  const results = papers.filter(row =>
    (!year.value || row.element.dataset.year === year.value) && terms.every(word => row.text.includes(word))
  );
  const byStatus = (row, value) => value === "all" || row.status === value;
  const byTopic = (row, value) => value === "all" || row.topics.includes(value);

  // Each button shows how many results selecting it would produce.
  const inTopic = results.filter(row => byTopic(row, topic));
  const inStatus = results.filter(row => byStatus(row, status));
  updateButtons(statuses, status, value => inTopic.filter(row => byStatus(row, value)).length);
  updateButtons(topics, topic, value => inStatus.filter(row => byTopic(row, value)).length);

  const visible = new Set(inTopic.filter(row => byStatus(row, status)));
  for (const row of papers) row.element.hidden = !visible.has(row);
  for (const group of groups) {
    const count = group.querySelectorAll("article:not([hidden])").length;
    group.hidden = count === 0;
    group.querySelector("h2 span").textContent = count;
  }
  feedback.hidden = status === "all" && topic === "all" && !year.value && !query.value;
  output.textContent = visible.size ? visible.size + (visible.size === 1 ? " paper" : " papers") : "No matching papers";
}

function reset() {
  query.value = "";
  year.value = "";
  status = topic = "all";
  filter();
}

function followKey() {
  const key = location.hash.slice(1);
  const group = groups.find(section => section.id === key);
  if (group) {
    if (group.hidden) reset();
    group.scrollIntoView();
    return;
  }
  const paper = papers.find(row => row.element.id === key || row.aliases.includes(key));
  if (!paper) return;
  if (paper.element.hidden) reset();
  if (location.hash.slice(1) !== paper.element.id) location.replace("#" + paper.element.id);
  paper.element.scrollIntoView();
}

for (const button of statuses) button.addEventListener("click", () => { status = button.dataset.status; filter(); });
for (const button of topics) button.addEventListener("click", () => { topic = button.dataset.topic; filter(); });
query.addEventListener("input", () => filter());
year.addEventListener("change", () => filter());
feedback.querySelector("button").addEventListener("click", () => { reset(); query.focus(); });
window.addEventListener("hashchange", followKey);

for (const button of document.querySelectorAll(".copy")) {
  button.hidden = false;
  const label = button.querySelector("span");
  label.setAttribute("aria-live", "polite");
  let timer;
  button.addEventListener("click", async () => {
    const code = button.closest(".snippet").querySelector("code");
    try {
      await navigator.clipboard.writeText(code.textContent);
      label.textContent = "Copied";
    } catch {
      const range = document.createRange();
      range.selectNodeContents(code);
      const selection = getSelection();
      selection.removeAllRanges();
      selection.addRange(range);
      label.textContent = "Selected for manual copy";
    }
    clearTimeout(timer);
    timer = setTimeout(() => { label.textContent = "Copy BibTeX"; }, 2500);
  });
}
filters.hidden = false;
filter();
followKey();
