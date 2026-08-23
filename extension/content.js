function normalizedText(value) {
  return (value || "").replace(/\s+/g, " ").trim();
}

function cleanRoomHeading(value) {
  const withoutBadge = normalizedText(value).replace(/\s*\(?\s*Task includes a deployable machine\s*\)?\s*$/i, "");
  const match = withoutBadge.match(/^Task\s*(\d+)\s*[:.\-–—]?\s*(.*)$/i);
  if (!match) return withoutBadge;
  return match[2] ? `Task ${match[1]}: ${match[2]}` : `Task ${match[1]}`;
}

function accessibleNodeText(node) {
  if (node.nodeType === Node.TEXT_NODE) return node.nodeValue || "";
  if (node.nodeType !== Node.ELEMENT_NODE && node.nodeType !== Node.DOCUMENT_FRAGMENT_NODE) return "";
  const element = node.nodeType === Node.ELEMENT_NODE ? node : null;
  let content = Array.from(node.childNodes, accessibleNodeText).join("");
  if (element && !content.trim()) {
    content = element.getAttribute("aria-label")
      || element.getAttribute("alt")
      || element.getAttribute("data-tooltip")
      || element.getAttribute("title")
      || "";
  }
  if (element && /^(P|DIV|LI|BR|H[1-6])$/.test(element.tagName)) content += "\n";
  return content;
}

function selectedPageText() {
  const selection = window.getSelection();
  if (!selection || selection.rangeCount === 0) return "";
  const fragments = [];
  for (let index = 0; index < selection.rangeCount; index += 1) {
    fragments.push(accessibleNodeText(selection.getRangeAt(index).cloneContents()));
  }
  const accessible = fragments.join("\n").replace(/[ \t]+\n/g, "\n").replace(/\n{3,}/g, "\n\n").trim();
  const native = selection.toString().trim();
  return accessible.replace(/\s/g, "").length > native.replace(/\s/g, "").length ? accessible : native;
}

function roomTaskHeadings(pageTitle) {
  const scoped = document.querySelectorAll("main h2, main h3, [role='main'] h2, [role='main'] h3");
  const candidates = scoped.length ? scoped : document.querySelectorAll("h2, h3");
  const ignored = new Set([
    normalizedText(pageTitle).toLowerCase(),
    "room progress",
    "answer the questions below",
    "questions",
    "resources"
  ]);
  const seen = new Set();
  const headings = [];
  for (const node of candidates) {
    if (node.hidden || node.getAttribute("aria-hidden") === "true") continue;
    const text = cleanRoomHeading(node.textContent);
    const key = text.toLowerCase();
    if (text.length < 2 || text.length > 160 || ignored.has(key) || seen.has(key)) continue;
    seen.add(key);
    headings.push(text);
    if (headings.length === 40) break;
  }
  const numberedTasks = headings.filter((text) => /^Task \d+(?::|$)/i.test(text));
  return numberedTasks.length ? numberedTasks : headings;
}

browser.runtime.onMessage.addListener((message) => {
  if (message?.type !== "MINI_PEKKA_PAGE_CONTEXT") return undefined;
  const heading = normalizedText(document.querySelector("h1")?.textContent);
  const title = heading || normalizedText(document.title.replace(/\s*[|–-]\s*TryHackMe.*$/i, "")) || "TryHackMe Room";
  return Promise.resolve({
    title,
    url: location.href,
    selection: selectedPageText(),
    taskHeadings: roomTaskHeadings(title)
  });
});
