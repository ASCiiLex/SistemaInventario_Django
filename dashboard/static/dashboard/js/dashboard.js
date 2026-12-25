// Dashboard: secciones plegables, gráfico de stock y refresco en tiempo real.
// Un solo archivo con defer: sin la cascada de módulos que había (ui, chart, realtime y state).
(function () {
    let categoryChart = null;
    let realtimeInitialized = false;

    // Secciones plegables

    function initMainSections() {
        document.querySelectorAll(".card-section").forEach(section => {
            const header = section.querySelector(".section-header");
            const content = section.querySelector(".section-content");
            const arrow = section.querySelector(".toggle-arrow");

            if (!header || !content || !arrow) return;

            if (section.dataset.bound === "true") return;
            section.dataset.bound = "true";

            // 🔥 SIEMPRE ABIERTO POR DEFECTO
            section.classList.remove("closed");
            content.style.display = "block";
            arrow.classList.add("arrow-up");
            arrow.classList.remove("arrow-down");

            header.addEventListener("click", () => {
                const nowClosed = section.classList.toggle("closed");

                content.style.display = nowClosed ? "none" : "block";
                arrow.classList.toggle("arrow-up", !nowClosed);
                arrow.classList.toggle("arrow-down", nowClosed);
            });
        });
    }

    function initSubSections() {
        document.querySelectorAll(".subsection").forEach(sub => {
            const header = sub.querySelector(".subsection-header");
            const content = sub.querySelector(".subsection-content");
            const arrow = sub.querySelector(".sub-toggle-arrow");

            if (!header || !content || !arrow) return;

            if (sub.dataset.bound === "true") return;
            sub.dataset.bound = "true";

            // 🔥 SIEMPRE CERRADO POR DEFECTO
            sub.classList.add("closed");
            content.style.display = "none";
            arrow.classList.add("sub-arrow-down");
            arrow.classList.remove("sub-arrow-up");

            header.addEventListener("click", () => {
                const nowClosed = sub.classList.toggle("closed");

                content.style.display = nowClosed ? "none" : "block";
                arrow.classList.toggle("sub-arrow-up", !nowClosed);
                arrow.classList.toggle("sub-arrow-down", nowClosed);
            });
        });
    }

    // Gráfico de stock

    function initChartSelector() {
        const selector = document.getElementById("chartSelector");
        if (!selector) return;

        if (selector.dataset.bound === "true") return;
        selector.dataset.bound = "true";

        selector.addEventListener("change", function () {
            loadChartData(this.value);
        });
    }

    function applyEmptyState(chart) {
        chart.data.labels = ["Sin datos"];
        chart.data.datasets[0].data = [0];
    }

    function initChart() {
        const canvas = document.getElementById("categoryChart");
        if (!canvas || !window.chartData) return;

        let labels = window.chartData.labels || [];
        let values = window.chartData.values || [];

        if (categoryChart) {
            categoryChart.destroy();
        }

        const chart = new Chart(canvas, {
            type: "bar",
            data: {
                labels: labels.length ? labels : ["Sin datos"],
                datasets: [{
                    label: "Stock",
                    data: values.length ? values : [0],
                    backgroundColor: "#0d6efd"
                }]
            },
            options: {
                responsive: true,
                maintainAspectRatio: false,
                indexAxis: "y",
                animation: false,
                scales: { x: { beginAtZero: true } }
            }
        });

        categoryChart = chart;
        initChartSelector();
    }

    async function loadChartData(tipo) {
        try {
            const loader = document.getElementById("chart-loader");
            if (loader) loader.style.display = "flex";

            const url = window.dashboardChartUrl.replace("TIPO", tipo);

            const response = await fetch(url);

            if (!response.ok) {
                console.warn("Chart response no OK:", tipo, url);
                return;
            }

            const data = await response.json();

            if (!categoryChart) {
                initChart();
                return;
            }

            const labels = data.labels || [];
            const values = data.values || [];

            if (!labels.length) {
                applyEmptyState(categoryChart);
            } else {
                categoryChart.data.labels = labels;
                categoryChart.data.datasets[0].data = values;
            }

            categoryChart.update();

        } catch (error) {
            console.error("Error gráfico:", error);
        } finally {
            const loader = document.getElementById("chart-loader");
            if (loader) loader.style.display = "none";
        }
    }

    function refreshChart() {
        const selector = document.getElementById("chartSelector");
        if (!selector) return;

        loadChartData(selector.value);
    }

    // Tiempo real

    function initRealtimeListeners() {
        if (realtimeInitialized) return;

        realtimeInitialized = true;

        document.body.addEventListener("inventory:stock_changed", () => {
            refreshChart();
        });
    }

    function initView() {
        initMainSections();
        initSubSections();
        initChart();
    }

    function initOnce() {
        initRealtimeListeners();
    }

    window.initView = initView;

    document.addEventListener("DOMContentLoaded", () => {
        initOnce();
        initView();
    });

    document.body.addEventListener("htmx:afterSwap", (e) => {
        if (e.target.id === "app") {
            initView();
        }
    });
})();
