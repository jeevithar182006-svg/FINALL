/**
 * Chart.js visualization helpers for AI Study Weakness Analyser
 */
window.StudyCharts = {
    renderDistributionChart: function (canvasId, strong, average, weak) {
        const ctx = document.getElementById(canvasId);
        if (!ctx || typeof Chart === "undefined") return;
        new Chart(ctx, {
            type: "doughnut",
            data: {
                labels: ["Strong (75-100%)", "Average (50-74%)", "Weak (<50%)"],
                datasets: [{
                    data: [strong, average, weak],
                    backgroundColor: ["#10b981", "#f59e0b", "#ef4444"],
                    borderWidth: 2,
                    borderColor: "#ffffff"
                }]
            },
            options: {
                responsive: true,
                maintainAspectRatio: false,
                plugins: {
                    legend: { position: "bottom" }
                },
                cutout: "65%"
            }
        });
    },

    renderSubjectComparisonChart: function (canvasId, labels, values) {
        const ctx = document.getElementById(canvasId);
        if (!ctx || typeof Chart === "undefined") return;
        const barColors = values.map(function (v) {
            if (v >= 75) return "#10b981";
            if (v >= 50) return "#f59e0b";
            return "#ef4444";
        });
        new Chart(ctx, {
            type: "bar",
            data: {
                labels: labels,
                datasets: [{
                    label: "Average Score (%)",
                    data: values,
                    backgroundColor: barColors,
                    borderRadius: 6
                }]
            },
            options: {
                responsive: true,
                maintainAspectRatio: false,
                scales: {
                    y: { beginAtZero: true, max: 100 }
                },
                plugins: {
                    legend: { display: false }
                }
            }
        });
    },

    renderTrendLineChart: function (canvasId, labels, values) {
        const ctx = document.getElementById(canvasId);
        if (!ctx || typeof Chart === "undefined") return;
        new Chart(ctx, {
            type: "line",
            data: {
                labels: labels,
                datasets: [{
                    label: "Assessment Score (%)",
                    data: values,
                    borderColor: "#4f46e5",
                    backgroundColor: "rgba(79, 70, 229, 0.12)",
                    fill: true,
                    tension: 0.3,
                    pointRadius: 4,
                    pointBackgroundColor: "#4f46e5"
                }]
            },
            options: {
                responsive: true,
                maintainAspectRatio: false,
                scales: {
                    y: { beginAtZero: true, max: 100 }
                }
            }
        });
    }
};
