def test_bibtex_report_preserves_references_and_notice_roles(client):
    response = client.post("/bibliography/check?file_format=bibtex", content=b"""
        @string{publisher = "Example"}
        @online{first, title = {Title with {Nested} Braces},
            month = jan, publisher = publisher,
            doi = {https://doi.org/10.1000/ORIGINAL.DOI}, pmid = "87654321"}
        @article{repeat, doi = {10.1000/original.doi}}
        @article{notice, doi = {10.1000/test.doi}}
        @article{missing, doi = {10.1000/missing}}
        @article{unknown, title = "No identifier"}
    """)
    assert response.status_code == 200
    report = response.json()
    assert [ref["status"] for ref in report["references"]] == [
        "matched", "matched", "matched", "no_match", "no_identifier",
    ]
    first, repeat, notice, *_ = report["references"]
    assert first["title"] == "Title with {Nested} Braces"
    assert first["doi"] == repeat["doi"] == "10.1000/original.doi"
    assert [match["kind"] for match in first["notices"][0]["identifier_matches"]] == [
        "original_paper_doi", "original_paper_pmid",
    ]
    assert notice["notices"][0]["identifier_matches"][0]["kind"] == "retraction_doi"
    assert len(report["records"]) == 1


def test_ris_report_reads_pubmed_links_and_explicit_accessions(client):
    response = client.post("/bibliography/check?file_format=ris", content=(
        "\ufeffTY  - JOUR\r\nT1  - An article\r\n"
        "UR  - https://pubmed.ncbi.nlm.nih.gov/87654321/\r\nER  -\r\n"
        "TY  - JOUR\r\nAN  - 87654321\r\nER  -\r\n"
        "TY  - JOUR\r\nAN  - 87654321\r\nDB  - PubMed\r\nER  -\r\n"
    ).encode())
    assert response.status_code == 200
    assert [ref["status"] for ref in response.json()["references"]] == [
        "matched", "no_identifier", "matched",
    ]


def test_bibliography_merges_notice_matches_across_batches(client):
    entries = [f"@article{{ref-{i}, doi = {{10.1000/paper-{i}}}}}" for i in range(199)]
    entries.append("@article{target, doi = {10.1000/original.doi}, pmid = {87654321}}")
    response = client.post(
        "/bibliography/check?file_format=bibtex", content="\n".join(entries).encode(),
    )
    assert response.status_code == 200
    report = response.json()
    assert len(report["references"]) == 200
    assert len(report["records"]) == 1
    assert len(report["references"][-1]["notices"][0]["identifier_matches"]) == 2


def test_bibliography_rejects_malformed_and_oversized_files(client):
    assert client.post("/bibliography/check?file_format=ris", content=b"TY  - JOUR").status_code == 422
    assert client.post(
        "/bibliography/check?file_format=bibtex", content=b"@article{good, title={Okay}}\n@article{broken",
    ).status_code == 422
    assert client.post("/bibliography/check?file_format=ris", content=b"\xff").status_code == 422
    assert client.post("/bibliography/check?file_format=ris", content=b"x" * (1024**2 + 1)).status_code == 413
