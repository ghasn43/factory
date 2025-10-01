
import streamlit as st
import pandas as pd
import plotly.express as px
import io
from pandas import ExcelWriter
from sim_engine import DEFAULT_PARAMS, run_replications

st.set_page_config(page_title="Factory Simulation Studio", layout="wide")
st.title("🏭 Factory Simulation Studio — KPI Reporting Edition")

st.sidebar.header("Simulation Parameters")
params = dict(DEFAULT_PARAMS)

params["sim_hours"] = st.sidebar.number_input("Simulation length (hours)", 1, 1000, value=DEFAULT_PARAMS["sim_hours"])
params["arrival_mean_min"] = st.sidebar.number_input("Mean interarrival time (min)", 1.0, 240.0, value=DEFAULT_PARAMS["arrival_mean_min"])

params["cut_capacity"] = st.sidebar.number_input("Cutting Machines", 1, 20, value=DEFAULT_PARAMS["cut_capacity"])
params["asm_capacity"] = st.sidebar.number_input("Assembly Machines", 1, 20, value=DEFAULT_PARAMS["asm_capacity"])

params["cut_time_mean_min"] = st.sidebar.number_input("Cutting mean time (min)", 0.1, 240.0, value=DEFAULT_PARAMS["cut_time_mean_min"])
params["cut_time_sigma_min"] = st.sidebar.number_input("Cutting sigma (min)", 0.1, 60.0, value=DEFAULT_PARAMS["cut_time_sigma_min"])
params["asm_time_mean_min"] = st.sidebar.number_input("Assembly mean time (min)", 0.1, 240.0, value=DEFAULT_PARAMS["asm_time_mean_min"])
params["asm_time_sigma_min"] = st.sidebar.number_input("Assembly sigma (min)", 0.1, 60.0, value=DEFAULT_PARAMS["asm_time_sigma_min"])

params["buffer_capacity"] = st.sidebar.number_input("Buffer Capacity (-1 = infinite)", -1, 5000, value=DEFAULT_PARAMS["buffer_capacity"])

params["cut_mtbf_min"] = st.sidebar.number_input("Cutting MTBF (min)", 0.0, 10000.0, value=DEFAULT_PARAMS["cut_mtbf_min"])
params["cut_mttr_min"] = st.sidebar.number_input("Cutting MTTR (min)", 0.0, 5000.0, value=DEFAULT_PARAMS["cut_mttr_min"])

# Labor & Shifts
params["labor_pool"] = st.sidebar.number_input("Shared Labor Pool (0=disabled)", 0, 100, value=DEFAULT_PARAMS["labor_pool"])
params["use_shifts"] = st.sidebar.checkbox("Use Shifts", value=DEFAULT_PARAMS["use_shifts"])
if params["use_shifts"]:
    params["shift_start_hour"] = st.sidebar.number_input("Shift Start Hour", 0, 23, value=DEFAULT_PARAMS["shift_start_hour"])
    params["shift_end_hour"] = st.sidebar.number_input("Shift End Hour", 1, 24, value=DEFAULT_PARAMS["shift_end_hour"])

# Costs
st.sidebar.subheader("Cost Parameters")
params["labor_rate_per_hour"] = st.sidebar.number_input("Labor Rate ($/hr)", 0.0, 1000.0, value=DEFAULT_PARAMS["labor_rate_per_hour"])
params["cut_machine_rate_per_hour"] = st.sidebar.number_input("Cutting Machine Rate ($/hr)", 0.0, 1000.0, value=DEFAULT_PARAMS["cut_machine_rate_per_hour"])
params["asm_machine_rate_per_hour"] = st.sidebar.number_input("Assembly Machine Rate ($/hr)", 0.0, 1000.0, value=DEFAULT_PARAMS["asm_machine_rate_per_hour"])
params["downtime_rate_per_hour"] = st.sidebar.number_input("Downtime Cost ($/hr)", 0.0, 5000.0, value=DEFAULT_PARAMS["downtime_rate_per_hour"])
params["electricity_price_per_kwh"] = st.sidebar.number_input("Electricity Price ($/kWh)", 0.0, 5.0, value=DEFAULT_PARAMS["electricity_price_per_kwh"])

replications = st.sidebar.number_input("Replications", 1, 50, value=5)

if st.button("Run Simulation"):
    runs, summary = run_replications(params, replications=replications)

    # KPI Table instead of JSON
    st.subheader("📊 Summary KPIs (Table)")
    kpi_table = pd.DataFrame([
        {"KPI": "Throughput (units/hr)", "Mean": summary["throughput_per_hour_mean_sd"][0], "Std Dev": summary["throughput_per_hour_mean_sd"][1]},
        {"KPI": "Flow Time (min)", "Mean": summary["avg_flow_time_min_mean_sd"][0], "Std Dev": summary["avg_flow_time_min_mean_sd"][1]},
        {"KPI": "WIP (units)", "Mean": summary["avg_wip_units_mean_sd"][0], "Std Dev": summary["avg_wip_units_mean_sd"][1]},
        {"KPI": "Utilization Cutting (%)", "Mean": summary["util_cut_pct_mean_sd"][0], "Std Dev": summary["util_cut_pct_mean_sd"][1]},
        {"KPI": "Utilization Assembly (%)", "Mean": summary["util_asm_pct_mean_sd"][0], "Std Dev": summary["util_asm_pct_mean_sd"][1]},
        {"KPI": "Cost per Unit ($)", "Mean": summary["cost_per_unit_mean_sd"][0], "Std Dev": summary["cost_per_unit_mean_sd"][1]},
    ])
    st.dataframe(kpi_table, use_container_width=True)

    st.subheader("📖 Interpretation")
    st.markdown(f"""
    - **Throughput**: ~{summary['throughput_per_hour_mean_sd'][0]:.2f} units/hr  
    - **Flow Time**: ~{summary['avg_flow_time_min_mean_sd'][0]:.1f} min (~{summary['avg_flow_time_min_mean_sd'][0]/60:.1f} hours)  
    - **WIP**: ~{summary['avg_wip_units_mean_sd'][0]:.2f} units  
    - **Utilization**: Cutting {summary['util_cut_pct_mean_sd'][0]:.1f}%, Assembly {summary['util_asm_pct_mean_sd'][0]:.1f}%  
    - **Cost per Unit**: ${summary['cost_per_unit_mean_sd'][0]:.2f}  
    """)

    # Throughput per replication
    df = pd.DataFrame({"rep": list(range(1, replications+1)), "completed": summary["completed_units_per_run"]})
    fig = px.bar(df, x="rep", y="completed", title="Completed Units per Replication")
    st.plotly_chart(fig, use_container_width=True)

    # WIP chart (Run 1)
    wip_df = pd.DataFrame(runs[0].wip_series, columns=["time_min", "wip"])
    fig2 = px.line(wip_df, x="time_min", y="wip", title="Work in Progress (Run 1)")
    st.plotly_chart(fig2, use_container_width=True)

    # Event log CSV
    log_df = pd.DataFrame(runs[0].event_log)
    csv = log_df.to_csv(index=False).encode()
    st.download_button("Download Event Log (Run 1 CSV)", csv, "event_log.csv", "text/csv")

    # Cost metrics
    st.subheader("💰 Cost Analysis (Run 1)")
    st.metric("Total Cost ($)", f"{runs[0].kpis.total_cost:,.2f}")
    st.metric("Cost per Unit ($)", f"{runs[0].kpis.cost_per_unit:,.2f}")

    # Cost Breakdown
    st.subheader("📊 Cost Breakdown (Run 1)")
    cost_data = runs[0].kpis.cost_breakdown
    cost_df = pd.DataFrame({"Category": list(cost_data.keys()), "Cost": list(cost_data.values())})
    fig3 = px.bar(cost_df, x="Category", y="Cost", title="Cost Breakdown by Category", text_auto=".2s")
    st.plotly_chart(fig3, use_container_width=True)

    # Excel Export
    st.subheader("📥 Export Results")
    rep_data = []
    for i, run in enumerate(runs, 1):
        row = {
            "Replication": i,
            "Completed Units": run.kpis.completed_units,
            "Throughput/hr": run.kpis.throughput_per_hour,
            "Avg Flow Time (min)": run.kpis.avg_flow_time_min,
            "Avg WIP": run.kpis.avg_wip_units,
            "Util Cutting (%)": run.kpis.util_cut_pct,
            "Util Assembly (%)": run.kpis.util_asm_pct,
            "Total Cost ($)": run.kpis.total_cost,
            "Cost per Unit ($)": run.kpis.cost_per_unit,
        }
        row.update(run.kpis.cost_breakdown)
        rep_data.append(row)
    rep_df = pd.DataFrame(rep_data)

    output = io.BytesIO()
    with ExcelWriter(output, engine="openpyxl") as writer:
        pd.DataFrame([summary]).to_excel(writer, index=False, sheet_name="Summary KPIs")
        rep_df.to_excel(writer, index=False, sheet_name="Replications")
    output.seek(0)

    st.download_button(
        label="Download Results as Excel",
        data=output,
        file_name="factory_sim_results.xlsx",
        mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    )
else:
    st.info("Set parameters on the left and click **Run Simulation**.")
