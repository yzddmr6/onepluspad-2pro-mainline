# SPDX-License-Identifier: BSD-3-Clause
# Control Link tokens and macros matching Srinivas Kandagatla's v6 patch series
# (tokens 50..58; drop this file once Control Link lands in
# linux-msm/audioreach-topology and the pinned kernel):
# https://lore.kernel.org/linux-sound/20261216080323.19893-11-srinivas.kandagatla@oss.qualcomm.com/
#
# AR_SUBGRAPH_CONTROL_LINK cannot reuse upstream AR_SUBGRAPH because
# AR_SUBGRAPH emits a single-tuple SectionData."NAME_PREFIX.sub_graph<idx>_data"
# section; here it must list both sub_graph<idx>_tuples and
# control_link<idx>_tuples. Callers must define AR_CONTROL_LINK(idx, ...) with
# the same index <idx>.
include(`util/util.m4') dnl

`SectionVendorTokens."audioreach_cl_tokens" {'
`        AR_TKN_U32_CONTROL_LINK_IID "50"'
`        AR_TKN_U32_CONTROL_LINK_PEER1_MOD_IID "51"'
`        AR_TKN_U32_CONTROL_LINK_PEER1_MOD_PORT_ID "52"'
`        AR_TKN_U32_CONTROL_LINK_PEER2_MOD_IID "53"'
`        AR_TKN_U32_CONTROL_LINK_PEER2_MOD_PORT_ID "54"'
`        AR_TKN_U32_CONTROL_LINK_INTENT0 "55"'
`        AR_TKN_U32_CONTROL_LINK_INTENT1 "56"'
`        AR_TKN_U32_CONTROL_LINK_INTENT2 "57"'
`        AR_TKN_U32_CONTROL_LINK_INTENT3 "58"'
`}'

dnl AR_CONTROL_LINK(index, iid, peer1-iid, peer1-port, peer2-iid, peer2-port, intent0, intent1, intent2, intent3)
define(`AR_CONTROL_LINK',
`'
`SectionVendorTuples."NAME_PREFIX.control_link$1_tuples" {'
`        tokens "audioreach_cl_tokens"'
`'
`        tuples."word.u32_data" {'
`                AR_TKN_U32_CONTROL_LINK_IID STR($2)'
`                AR_TKN_U32_CONTROL_LINK_PEER1_MOD_IID STR($3)'
`                AR_TKN_U32_CONTROL_LINK_PEER1_MOD_PORT_ID STR($4)'
`                AR_TKN_U32_CONTROL_LINK_PEER2_MOD_IID STR($5)'
`                AR_TKN_U32_CONTROL_LINK_PEER2_MOD_PORT_ID STR($6)'
`                AR_TKN_U32_CONTROL_LINK_INTENT0 STR($7)'
`                AR_TKN_U32_CONTROL_LINK_INTENT1 STR($8)'
`                AR_TKN_U32_CONTROL_LINK_INTENT2 STR($9)'
`                AR_TKN_U32_CONTROL_LINK_INTENT3 STR($10)'
`        }'
`}') dnl

dnl AR_SUBGRAPH_CONTROL_LINK(index, graph-id, sub-graph-id, perf-mode, dir, sid)
define(`AR_SUBGRAPH_CONTROL_LINK',
`'
`SectionVendorTuples."NAME_PREFIX.sub_graph$1_tuples" {'
`        tokens "audioreach_tokens"'
`        tuples."word.u32_data" {'
`                AR_TKN_U32_SUB_GRAPH_INSTANCE_ID STR($3)'
`                AR_TKN_DAI_INDEX STR($2)'
`                AR_TKN_U32_SUB_GRAPH_PERF_MODE STR($4)'
`                AR_TKN_U32_SUB_GRAPH_DIRECTION STR($5)'
`                AR_TKN_U32_SUB_GRAPH_SCENARIO_ID STR($6)'
`        }'
`}'
`'
`SectionData."NAME_PREFIX.sub_graph$1_data" {'
`        tuples ['
`                "NAME_PREFIX.sub_graph$1_tuples"'
`                "NAME_PREFIX.control_link$1_tuples"'
`        ]'
`}') dnl
