"""Small browser entry points for the API and MCP services."""


def _page(title: str, content: str) -> str:
    return f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>{title}</title>
  <style>
    :root {{ color-scheme: light; }}
    body {{ margin: 0; background: #fff; color: #222;
           font: 17px/1.6 system-ui, sans-serif; }}
    main {{ max-width: 36rem; margin: 12vh auto; padding: 0 1.5rem; }}
    h1 {{ font-size: 1.75rem; line-height: 1.25; letter-spacing: -0.025em; }}
    p {{ margin: 1.25rem 0; }}
    a {{ color: #2455a4; text-underline-offset: 0.2em; }}
    a:focus-visible {{ outline: 2px solid currentColor; outline-offset: 4px; }}
    code {{ font-size: 0.9em; overflow-wrap: anywhere; user-select: all; }}
    footer {{ margin-top: 3rem; font-size: 0.875rem; }}
  </style>
</head>
<body>
  <main>
    <h1>{title}</h1>
    {content}
    <footer><a href="https://github.com/ToruOkadaOi/retraction_api">Source on GitHub</a></footer>
  </main>
</body>
</html>
"""


API_HOMEPAGE = _page(
    "Retraction Watch API",
    """<p>Search the Retraction Watch database for retractions, corrections,
    expressions of concern, and reinstatements.</p>
    <p><a href="/bibliography">Check a bibliography</a></p>
    <p><a href="/dataset/changes">Latest dataset changes (JSON)</a></p>
    <p><a href="/docs">API documentation</a></p>""",
)

MCP_HOMEPAGE = _page(
    "Retraction Watch MCP",
    """<p>Paste this URL into your MCP client.</p>
    <p><code>https://retraction-watch-mcp.onrender.com/mcp</code></p>""",
)


BIBLIOGRAPHY_HOMEPAGE = _page(
    "Check a bibliography",
    """<p>Upload a UTF-8 BibTeX (.bib) or RIS (.ris) file to check its DOIs and PubMed IDs
    against Retraction Watch. Files can contain up to 1,000 references and be at most 1 MiB.</p>
    <p>A reference with no matching notice may still have issues.</p>
    <form id="checker">
      <label for="file">Bibliography file</label><br>
      <input id="file" type="file" accept=".bib,.bibtex,.ris" required>
      <button type="submit">Check references</button>
    </form>
    <p id="status" role="status"></p>
    <a id="download" download="bibliography-report.json" hidden>Download JSON report</a>
    <div id="results"></div>
    <script>
      const form = document.querySelector("#checker");
      const fileInput = document.querySelector("#file");
      const status = document.querySelector("#status");
      const download = document.querySelector("#download");
      const results = document.querySelector("#results");
      const button = form.querySelector("button");
      let reportUrl;

      form.addEventListener("submit", async (event) => {
        event.preventDefault();
        results.replaceChildren();
        download.hidden = true;
        if (reportUrl) URL.revokeObjectURL(reportUrl);

        const file = fileInput.files[0];
        const extension = file.name.split(".").pop().toLowerCase();
        if (!["bib", "bibtex", "ris"].includes(extension) || file.size > 1048576) {
          status.textContent = "Choose a BibTeX or RIS file of at most 1 MiB.";
          return;
        }

        button.disabled = true;
        status.textContent = "Checking references…";
        try {
          const format = extension === "ris" ? "ris" : "bibtex";
          const response = await fetch("/bibliography/check?file_format=" + format, {
            method: "POST",
            headers: {"Content-Type": "text/plain"},
            body: file,
          });
          const report = await response.json();
          if (!response.ok) throw new Error(
            typeof report.detail === "string" ? report.detail : "The bibliography could not be checked."
          );

          const {references} = report;
          const matched = references.filter(reference => reference.status === "matched").length;
          status.textContent = matched + " of " + references.length + " references matched a notice.";
          reportUrl = URL.createObjectURL(new Blob(
            [JSON.stringify(report, null, 2)], {type: "application/json"}
          ));
          download.href = reportUrl;
          download.hidden = false;

          const list = document.createElement("ol");
          for (const reference of references) {
            const item = document.createElement("li");
            const title = reference.title || reference.key || reference.doi ||
              reference.pubmed_id || "Untitled reference";
            const heading = document.createElement("strong");
            heading.textContent = title;
            item.append(heading);
            if (reference.notices.length) {
              const notices = document.createElement("ul");
              for (const notice of reference.notices) {
                const entry = document.createElement("li");
                const link = document.createElement("a");
                link.href = "/articles/" + notice.record_id;
                link.textContent = notice.retraction_nature || "View notice";
                entry.append(link);
                notices.append(entry);
              }
              item.append(notices);
            } else {
              item.append(reference.status === "no_identifier"
                ? " — No DOI or PubMed ID found." : " — No matching notice.");
            }
            list.append(item);
          }
          results.append(list);
        } catch (error) {
          status.textContent = error.message || "The bibliography could not be checked.";
        } finally {
          button.disabled = false;
        }
      });
    </script>""",
)
