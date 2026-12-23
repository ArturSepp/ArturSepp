(() => {
  // Ignore query parameters and citation fragments when checking the live page.
  if (location.origin + location.pathname !== $page ||
      navigator.globalPrivacyControl || navigator.doNotTrack === "1" ||
      window.sc_project !== undefined) return;

  window.sc_project = $project;
  window.sc_security = $security;
  window.sc_invisible = 1;
  const counter = document.createElement("script");
  counter.async = true;
  counter.src = "https://www.statcounter.com/counter/counter.js";
  document.head.appendChild(counter);
})();
