/**
 * Vanilla JavaScript helpers for AI Study Weakness Analyser
 */
document.addEventListener("DOMContentLoaded", function () {
    const filterSelectOptions = function (select) {
        const searchControl = document.querySelector(
            '[data-filter-select="' + select.id + '"]'
        );
        const search = searchControl ? searchControl.value.trim().toLowerCase() : "";
        const parentId = select.getAttribute("data-filter-parent");
        const parent = parentId ? document.getElementById(parentId) : null;

        Array.from(select.options).forEach(function (option) {
            if (!option.value) return;
            const parentMatches = !parent ||
                option.dataset.parent === parent.value;
            const searchText = (option.dataset.search || option.textContent).toLowerCase();
            const searchMatches = !search || searchText.includes(search);
            option.hidden = !(parentMatches && searchMatches);
            option.disabled = option.hidden;
        });
        if (select.selectedOptions.length && select.selectedOptions[0].disabled) {
            select.value = "";
        }
    };

    document.querySelectorAll("[data-filter-select]").forEach(function (input) {
        const select = document.getElementById(input.dataset.filterSelect);
        if (!select) return;
        input.addEventListener("input", function () {
            filterSelectOptions(select);
        });
        filterSelectOptions(select);
    });

    document.querySelectorAll("select[data-filter-parent]").forEach(function (select) {
        const parent = document.getElementById(select.dataset.filterParent);
        if (!parent) return;
        parent.addEventListener("change", function () {
            filterSelectOptions(select);
        });
        filterSelectOptions(select);
    });

    // 1. Cascading Subject -> Topic dropdown on Assessment Add/Edit pages
    const subjectSelect = document.getElementById("subjectSelect");
    const topicSelect = document.getElementById("topicSelect");

    if (subjectSelect && topicSelect) {
        const preselectedTopic = topicSelect.getAttribute("data-selected-topic") || "";

        const loadTopicsForSubject = function (subjectId, selectedTopicId) {
            topicSelect.innerHTML = '<option value="">Loading topics...</option>';
            if (!subjectId) {
                topicSelect.innerHTML = '<option value="">-- Select Subject First --</option>';
                return;
            }
            fetch("/api/subjects/" + encodeURIComponent(subjectId) + "/topics")
                .then(function (resp) {
                    if (!resp.ok) throw new Error("Failed to load topics");
                    return resp.json();
                })
                .then(function (data) {
                    const topics = data.topics || [];
                    if (topics.length === 0) {
                        topicSelect.innerHTML = '<option value="">No topics found under this subject</option>';
                        return;
                    }
                    topicSelect.innerHTML = '<option value="">-- Select Topic --</option>';
                    topics.forEach(function (topic) {
                        const opt = document.createElement("option");
                        opt.value = topic.id;
                        opt.textContent = topic.name;
                        opt.dataset.search = topic.name + " " + (topic.unit || "");
                        if (String(topic.id) === String(selectedTopicId)) {
                            opt.selected = true;
                        }
                        topicSelect.appendChild(opt);
                    });
                    filterSelectOptions(topicSelect);
                })
                .catch(function () {
                    topicSelect.innerHTML = '<option value="">Unable to load topics</option>';
                });
        };

        subjectSelect.addEventListener("change", function () {
            loadTopicsForSubject(subjectSelect.value, "");
        });

        if (subjectSelect.value) {
            loadTopicsForSubject(subjectSelect.value, preselectedTopic);
        }
    }

    // 2. Live percentage preview on Assessment form
    const marksInput = document.getElementById("marksObtained");
    const totalInput = document.getElementById("totalMarks");
    const previewBadge = document.getElementById("percentagePreview");

    if (marksInput && totalInput && previewBadge) {
        const updatePercentagePreview = function () {
            const marks = parseFloat(marksInput.value);
            const total = parseFloat(totalInput.value);
            if (!isNaN(marks) && !isNaN(total) && total > 0 && marks >= 0 && marks <= total) {
                const pct = ((marks / total) * 100).toFixed(2);
                previewBadge.textContent = pct + "%";
                previewBadge.className = "badge fs-6 " + (
                    pct >= 75 ? "badge-strong" : pct >= 50 ? "badge-average" : "badge-weak"
                );
            } else {
                previewBadge.textContent = "--%";
                previewBadge.className = "badge fs-6 badge-neutral";
            }
        };
        marksInput.addEventListener("input", updatePercentagePreview);
        totalInput.addEventListener("input", updatePercentagePreview);
        updatePercentagePreview();
    }

    // 3. Shared Bootstrap delete confirmation modal wiring
    const deleteModal = document.getElementById("confirmDeleteModal");
    if (deleteModal) {
        deleteModal.addEventListener("show.bs.modal", function (event) {
            const trigger = event.relatedTarget;
            if (!trigger) return;
            const actionUrl = trigger.getAttribute("data-delete-url");
            const itemName = trigger.getAttribute("data-item-name") || "this record";
            const form = document.getElementById("confirmDeleteForm");
            const label = document.getElementById("confirmDeleteItemName");
            if (form && actionUrl) form.action = actionUrl;
            if (label) label.textContent = itemName;
        });
    }

    // 4. Password visibility toggle buttons
    document.querySelectorAll(".toggle-password-btn").forEach(function (btn) {
        btn.addEventListener("click", function () {
            const targetId = btn.getAttribute("data-target");
            const input = document.getElementById(targetId);
            if (!input) return;
            const icon = btn.querySelector("i");
            if (input.type === "password") {
                input.type = "text";
                if (icon) icon.className = "bi bi-eye-slash";
                btn.setAttribute("aria-label", "Hide password");
            } else {
                input.type = "password";
                if (icon) icon.className = "bi bi-eye";
                btn.setAttribute("aria-label", "Show password");
            }
        });
    });

    // 5. Academic Program dropdown ("Other" reveals custom input)
    const programSelect = document.getElementById("academicProgramSelect");
    const customProgramWrap = document.getElementById("customAcademicProgramWrap");
    if (programSelect && customProgramWrap) {
        const syncCustomProgram = function () {
            if (programSelect.value === "Other") {
                customProgramWrap.classList.remove("d-none");
            } else {
                customProgramWrap.classList.add("d-none");
            }
        };
        programSelect.addEventListener("change", syncCustomProgram);
        syncCustomProgram();
    }
});
