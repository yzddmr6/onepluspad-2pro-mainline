# SPDX-License-Identifier: BSD-3-Clause
# AWINIC SKTune static ADSP modules (0x10013d00/01/02) from stock erhai ColorOS
# adsp.mbn / vendor_sun_mtp_acdb_cal.acdb (SG 0xb0000002 / 0xb00000d5).
#
# AR_MODULE_SKTUNE_RX expects SectionData."NAME_PREFIX.sktune_rx<index>_cfg"
# (SND_SOC_AR_TPLG_MODULE_CFG_TYPE) to be defined by the board recipe and
# placed last in the widget's private data (matching module_mfc_cfg.m4).
include(`util/util.m4') dnl

dnl AR_MODULE_SKTUNE_PRE(index, sgidx, contidx, iid, dst-iid)
define(`AR_MODULE_SKTUNE_PRE',
`'
`SectionVendorTuples."NAME_PREFIX.sktune_pre$1_tuples" {'
`        tokens "audioreach_tokens"'
`        tuples."word.u32_data" {'
`                AR_TKN_U32_MODULE_INSTANCE_ID STR($4)'
`                AR_TKN_U32_MODULE_ID "0x10013d02"'
`                AR_TKN_U32_MODULE_MAX_IP_PORTS "1"'
`                AR_TKN_U32_MODULE_MAX_OP_PORTS "1"'
`                AR_TKN_U32_MODULE_SRC_OP_PORT_ID "1"'
`                AR_TKN_U32_MODULE_DST_IN_PORT_ID "2"'
`                AR_TKN_U32_MODULE_SRC_INSTANCE_ID STR($4)'
`                AR_TKN_U32_MODULE_DST_INSTANCE_ID STR($5)'
`        }'
`}'
`SectionData."NAME_PREFIX.sktune_pre$1_data" {'
`        tuples "NAME_PREFIX.sktune_pre$1_tuples"'
`}'
`SectionWidget."NAME_PREFIX.sktune_pre$1" {'
`        index STR($1)'
`        type "src"'
`        no_pm "true"'
`        subseq "10"'
`        data ['
`                "NAME_PREFIX.sub_graph$2_data"'
`                "NAME_PREFIX.container$3_data"'
`                "NAME_PREFIX.sktune_pre$1_data"'
`        ]'
`}') dnl

dnl AR_MODULE_SKTUNE_RX(index, sgidx, contidx, iid, dst-iid)
define(`AR_MODULE_SKTUNE_RX',
`'
`SectionVendorTuples."NAME_PREFIX.sktune_rx$1_tuples" {'
`        tokens "audioreach_tokens"'
`        tuples."word.u32_data" {'
`                AR_TKN_U32_MODULE_INSTANCE_ID STR($4)'
`                AR_TKN_U32_MODULE_ID "0x10013d01"'
`                AR_TKN_U32_MODULE_MAX_IP_PORTS "1"'
`                AR_TKN_U32_MODULE_MAX_OP_PORTS "1"'
`                AR_TKN_U32_MODULE_SRC_OP_PORT_ID "1"'
`                AR_TKN_U32_MODULE_DST_IN_PORT_ID "2"'
`                AR_TKN_U32_MODULE_SRC_INSTANCE_ID STR($4)'
`                AR_TKN_U32_MODULE_DST_INSTANCE_ID STR($5)'
`        }'
`}'
`SectionData."NAME_PREFIX.sktune_rx$1_data" {'
`        tuples "NAME_PREFIX.sktune_rx$1_tuples"'
`}'
`SectionWidget."NAME_PREFIX.sktune_rx$1" {'
`        index STR($1)'
`        type "src"'
`        no_pm "true"'
`        subseq "10"'
`        data ['
`                "NAME_PREFIX.sub_graph$2_data"'
`                "NAME_PREFIX.container$3_data"'
`                "NAME_PREFIX.sktune_rx$1_data"'
`                "NAME_PREFIX.sktune_rx$1_cfg"'
`        ]'
`}') dnl

dnl AR_MODULE_SKTUNE_VI(index, sgidx, contidx, iid)
define(`AR_MODULE_SKTUNE_VI',
`'
`SectionVendorTuples."NAME_PREFIX.sktune_vi$1_tuples" {'
`        tokens "audioreach_tokens"'
`        tuples."word.u32_data" {'
`                AR_TKN_U32_MODULE_INSTANCE_ID STR($4)'
`                AR_TKN_U32_MODULE_ID "0x10013d00"'
`                AR_TKN_U32_MODULE_MAX_IP_PORTS "1"'
`                AR_TKN_U32_MODULE_MAX_OP_PORTS "0"'
`                AR_TKN_U32_MODULE_SRC_OP_PORT_ID "0"'
`                AR_TKN_U32_MODULE_DST_IN_PORT_ID "0"'
`                AR_TKN_U32_MODULE_SRC_INSTANCE_ID STR($4)'
`                AR_TKN_U32_MODULE_DST_INSTANCE_ID "0"'
`        }'
`}'
`SectionData."NAME_PREFIX.sktune_vi$1_data" {'
`        tuples "NAME_PREFIX.sktune_vi$1_tuples"'
`}'
`SectionWidget."NAME_PREFIX.sktune_vi$1" {'
`        index STR($1)'
`        type "src"'
`        no_pm "true"'
`        subseq "10"'
`        data ['
`                "NAME_PREFIX.sub_graph$2_data"'
`                "NAME_PREFIX.container$3_data"'
`                "NAME_PREFIX.sktune_vi$1_data"'
`        ]'
`}') dnl
