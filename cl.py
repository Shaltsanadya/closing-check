# app.py
import hashlib
import streamlit as st
import pandas as pd
from google.cloud import bigquery
from google.oauth2 import service_account

st.set_page_config(page_title="Hierarchy Validator", layout="wide")
st.title("BigQuery vs Hierarchy Mapping Validator")

# ---------- CONFIG ----------
CREDENTIAL_PATH = "skintific-data-warehouse-ea77119e2e7a.json"
HIERARCHY_FILE  = "hierarchy_mapping.xlsx"
HIERARCHY_COLS  = ["Region", "Distributor Name", "SPV Name", "SE"]

BQ_TO_MAP = {
    "region":      "Region",
    "distributor": "Distributor Name",
    "spv":         "SPV Name",
    "se":          "SE",
}

SHOW_COLS = ["Region", "Distributor Name", "brand", "store_code", "store_name",
             "reference_id", "SPV Name", "SE", "Value"]

# ---------- LOAD ----------
@st.cache_resource
def get_bq_client(path):
    creds = service_account.Credentials.from_service_account_file(path)
    return bigquery.Client(credentials=creds, project=creds.project_id)

@st.cache_data
def load_mapping(path):
    df = pd.read_excel(path)[HIERARCHY_COLS]
    for c in HIERARCHY_COLS:
        df[c] = df[c].astype(str).str.strip()
        df[c] = df[c].str.replace(r"[–—]", "-", regex=True)
    return df.drop_duplicates()

@st.cache_data
def load_sheet(path):
    try:
        return pd.read_excel(path, sheet_name="Sheet1")
    except Exception:
        return None

@st.cache_data
def load_dict_sheet(path):
    try:
        return pd.read_excel(path, sheet_name="Dict")
    except Exception:
        return None

@st.cache_data(ttl=600)
def fetch_bq(_client, query):
    return _client.query(query).to_dataframe()

# ---------- TABS ----------
tab_val, tab_fix = st.tabs(["🔍 Validasi", "✅ Progress Fix"])

# ================================================================
# TAB 1 — VALIDASI
# ================================================================
with tab_val:
    query = st.text_area(
        "BigQuery SQL",
        """SELECT region, distributor, brand, order_date, store_code, store_name,
       reference_id, spv, se, sum(stValue) as Value
FROM `dms.gt_st_all_mv`
WHERE order_date BETWEEN '2026-05-01' AND '2026-05-31'
  AND (brand = "G2G" OR brand = "BODIBREZE" OR brand = "NEXTPRIME") and region = "Sulawesi 1"
GROUP BY ALL""",
        height=160,
    )

    if st.button("Run Validation"):
        try:
            client = get_bq_client(CREDENTIAL_PATH)
            df_bq  = fetch_bq(client, query)

            # rename + normalisasi
            df_bq = df_bq.rename(columns=BQ_TO_MAP)
            for c in HIERARCHY_COLS:
                df_bq[c] = df_bq[c].astype(str).str.strip().replace({"nan": None, "None": None})
                df_bq[c] = df_bq[c].str.replace(r"[–—]", "-", regex=True)

            # ---------- DICT PREVIEW ----------
            df_dict = load_dict_sheet(HIERARCHY_FILE)
            if df_dict is not None and not df_dict.empty:
                with st.expander("📖 Dictionary Mapping (Sheet: DICT)", expanded=False):
                    n_cols = len(df_dict.columns)
                    col_cfg = {col: st.column_config.TextColumn(col, width="medium")
                               for col in df_dict.columns}
                    st.caption(
                        f"🗂 **{HIERARCHY_FILE}** · Sheet **DICT** · "
                        f"{len(df_dict):,} baris · {n_cols} kolom"
                    )
                    search_val = st.text_input(
                        "🔍 Filter dictionary…", key="dict_search",
                        placeholder="Ketik untuk filter semua kolom…",
                    )
                    if search_val.strip():
                        mask_dict = df_dict.apply(
                            lambda s: s.astype(str).str.contains(search_val, case=False, na=False)
                        ).any(axis=1)
                        df_show = df_dict[mask_dict].reset_index(drop=True)
                        st.caption(f"Ditemukan **{len(df_show)}** baris yang cocok.")
                    else:
                        df_show = df_dict
                    st.dataframe(df_show, use_container_width=True,
                                 height=min(400, 38 + len(df_show) * 35),
                                 column_config=col_cfg)
            else:
                st.info("ℹ️ Sheet **DICT** tidak ditemukan di file hierarchy_mapping.")

            st.divider()

            # ------- MAPPING SPV-SE ---------
            df_spv_se = load_sheet(HIERARCHY_FILE)
            if df_spv_se is not None and not df_spv_se.empty:
                with st.expander("📖 Mapping SPV-SE (Sheet: Sheet1)", expanded=False):
                    col_cfg = {col: st.column_config.TextColumn(col, width="medium") for col in df_spv_se.columns}
                    st.caption(f"🗂 **{HIERARCHY_FILE}** · Sheet **Sheet1** · {len(df_spv_se):,} baris · {len(df_spv_se.columns)} kolom")
                    search_val2 = st.text_input("🔍 Filter…", key="spv_se_search", placeholder="Ketik untuk filter semua kolom…")
                    if search_val2.strip():
                        mask = df_spv_se.apply(lambda s: s.astype(str).str.contains(search_val2, case=False, na=False)).any(axis=1)
                        df_show2 = df_spv_se[mask].reset_index(drop=True)
                        st.caption(f"Ditemukan **{len(df_show2)}** baris.")
                    else:
                        df_show2 = df_spv_se
                    st.dataframe(df_show2, use_container_width=True, height=min(400, 38 + len(df_show2) * 35), column_config=col_cfg)
            else:
                st.info("ℹ️ Sheet **Sheet1** tidak ditemukan.")

            st.divider()

            # ---------- BQ RESULT ----------
            st.subheader("BigQuery Result")
            st.write(f"Rows: {len(df_bq)}")
            st.dataframe(df_bq, use_container_width=True)

            # ---------- NULL CHECK ----------
            st.subheader("🔴 Null / Blank Check")
            show_null = [c for c in SHOW_COLS if c in df_bq.columns]

            def is_blank(series):
                return series.isnull() | (series.astype(str).str.strip() == "")

            # --- SPV ---
            mask_spv = is_blank(df_bq["SPV Name"])
            if mask_spv.any():
                df_spv_blank = (df_bq.loc[mask_spv, show_null]
                                .drop_duplicates(subset=["store_code"])
                                .reset_index(drop=True))
                st.markdown(f"#### SPV Blank — {mask_spv.sum()} baris · {len(df_spv_blank)} store unik")
                st.dataframe(df_spv_blank, use_container_width=True)
            else:
                st.markdown("#### SPV Blank")
                st.success("✅ Tidak ada SPV yang blank.")

            st.divider()

            # --- SE ---
            mask_se = is_blank(df_bq["SE"])
            if mask_se.any():
                df_se_blank = (df_bq.loc[mask_se, show_null]
                               .drop_duplicates(subset=["store_code"])
                               .reset_index(drop=True))
                st.markdown(f"#### SE Blank — {mask_se.sum()} baris · {len(df_se_blank)} store unik")
                st.dataframe(df_se_blank, use_container_width=True)
            else:
                st.markdown("#### SE Blank")
                st.success("✅ Tidak ada SE yang blank.")

            # ---------- HIERARCHY MISMATCH ----------
            st.subheader("🟠 Rows NOT matching hierarchy mapping")
            df_map = load_mapping(HIERARCHY_FILE)
            blank_mask = pd.concat(
                [df_bq[c].isnull() | (df_bq[c].astype(str).str.strip() == "")
                 for c in HIERARCHY_COLS], axis=1,
            ).any(axis=1)
            df_clean = df_bq[~blank_mask].copy()

            df_unique = df_clean[HIERARCHY_COLS].drop_duplicates()
            merged    = df_unique.merge(df_map.assign(_match=1), on=HIERARCHY_COLS, how="left")
            df_mismatch = merged[merged["_match"].isna()].drop(columns=["_match"]).copy()

            if df_mismatch.empty:
                st.success("All rows match hierarchy.")
                st.session_state.pop("mismatch_edit_df",   None)
                st.session_state.pop("mismatch_data_hash", None)
            else:
                set_reg_dist = set(zip(df_map["Region"], df_map["Distributor Name"]))
                set_dist_spv = set(zip(df_map["Distributor Name"], df_map["SPV Name"]))
                set_spv_se   = set(zip(df_map["SPV Name"], df_map["SE"]))

                def reason(row):
                    problems = []
                    if (row["Region"], row["Distributor Name"]) not in set_reg_dist:
                        problems.append("Distributor tidak sesuai Region")
                    if (row["Distributor Name"], row["SPV Name"]) not in set_dist_spv:
                        problems.append("SPV tidak sesuai Distributor")
                    if (row["SPV Name"], row["SE"]) not in set_spv_se:
                        problems.append("SE tidak sesuai SPV")
                    return ", ".join(problems) if problems else "kombinasi tidak ada di mapping"

                df_mismatch["Status"] = df_mismatch.apply(reason, axis=1)

                extra_cols = [c for c in SHOW_COLS if c in df_clean.columns and c not in HIERARCHY_COLS]
                df_mismatch_show = df_mismatch.merge(
                    df_clean[HIERARCHY_COLS + extra_cols].drop_duplicates(subset=HIERARCHY_COLS),
                    on=HIERARCHY_COLS, how="left",
                )
                show_mis = [c for c in SHOW_COLS if c in df_mismatch_show.columns] + ["Status"]

                st.write(f"Mismatch unique combinations: {len(df_mismatch_show)}")
                st.dataframe(df_mismatch_show[show_mis], use_container_width=True)

                # simpan ke session_state untuk dipakai di tab Progress Fix
                _data_hash = hashlib.md5(
                    df_mismatch_show[HIERARCHY_COLS].to_csv(index=False).encode()
                ).hexdigest()

                if st.session_state.get("mismatch_data_hash") != _data_hash:
                    # data berubah → reset centang
                    _base = df_mismatch_show[show_mis].copy().reset_index(drop=True)
                    _base.insert(0, "✅ Fixed", False)
                    st.session_state["mismatch_edit_df"]   = _base
                    st.session_state["mismatch_data_hash"] = _data_hash

                st.info("💡 Buka tab **✅ Progress Fix** untuk menandai baris yang sudah diperbaiki.")

                # transaksi terdampak
                df_affected = df_clean.merge(
                    df_mismatch[HIERARCHY_COLS + ["Status"]], on=HIERARCHY_COLS, how="inner",
                )
                st.write(f"Total transaksi terdampak: {len(df_affected)}")
                show_aff = [c for c in SHOW_COLS if c in df_affected.columns] + ["Status"]
                st.dataframe(df_affected[show_aff], use_container_width=True)

        except Exception as e:
            st.error(f"Error: {e}")

# ================================================================
# TAB 2 — PROGRESS FIX (sepenuhnya di luar blok button)
# ================================================================
with tab_fix:
    if "mismatch_edit_df" not in st.session_state:
        st.info("⬅️ Jalankan **Run Validation** di tab Validasi terlebih dahulu.")
    else:
        df_edit = st.session_state["mismatch_edit_df"]
        n_total = len(df_edit)
        show_mis_cols = [c for c in df_edit.columns if c != "✅ Fixed"]

        st.subheader("🟠 Progress Fix — Mismatch Hierarchy")

        col_m1, col_m2, col_m3, col_rst = st.columns([1, 1, 1, 3])

        edited_df = st.data_editor(
            df_edit,
            use_container_width=True,
            hide_index=True,
            column_config={
                "✅ Fixed": st.column_config.CheckboxColumn(
                    "✅ Fixed", default=False, width="small",
                ),
            },
            disabled=show_mis_cols,
        )
        # simpan balik ke session_state → persist antar rerun
        st.session_state["mismatch_edit_df"] = edited_df

        n_fixed = int(edited_df["✅ Fixed"].sum())
        col_m1.metric("Total Mismatch", n_total)
        col_m2.metric("✅ Sudah Fixed", n_fixed)
        col_m3.metric("⚠️ Belum Fixed", n_total - n_fixed)
        with col_rst:
            st.write("")
            if st.button("🔄 Reset Semua Centang", key="reset_fixed"):
                reset_df = df_edit.copy()
                reset_df["✅ Fixed"] = False
                st.session_state["mismatch_edit_df"] = reset_df
                st.rerun()
