# SPDX-License-Identifier: BSD-3-Clause
# Copyright, Linaro Ltd, 2023
# Graphs derived from the upstream SM8550-HDK AudioReach topology.
# Board microphone selection is provided by the codec routes and UCM.
# Speaker path wires stock AWINIC SKTune active crossover and VI-Sense.
include(`audioreach/audioreach.m4')
include(`audioreach/stream-subgraph.m4')
include(`audioreach/device-subgraph.m4')
include(`util/route.m4')
include(`util/mixer.m4')
include(`audioreach/tokens.m4')
include(`audioreach/module_tdm.m4')
include(`audioreach/module_mfc_cfg.m4')
include(`audioreach/control_link.m4')
include(`audioreach/module_sktune.m4')

# Standard 2-channel stereo S16_LE front end matching stock DeviceRX_Speaker
# SKTune Pre input. q6apm-dai playback advertises up to 8 channels, while
# q6apm_dai_hardware_playback.formats limits formats to S16_LE | S24_LE and
# audioreach_pcm_set_media_format() / audioreach_shmem_set_media_format()
# reject more than 4 channels.
STREAM_SG_PCM_ADD(audioreach/subgraph-stream-vol-playback.m4, FRONTEND_DAI_MULTIMEDIA1,
	`S16_LE', 48000, 48000, 2, 2,
	0x00004001, 0x00004001, 0x00006001, `110000')

# DisplayPort uses its own PCM; the microphone and speaker PCM numbers stay
# unchanged. The stock AudioReach endpoint uses 24-bit samples.
STREAM_SG_PCM_ADD(audioreach/subgraph-stream-vol-playback.m4, FRONTEND_DAI_MULTIMEDIA2,
	`S24_LE', 48000, 48000, 2, 2,
	0x00004002, 0x00004002, 0x00006030, `110000')

STREAM_SG_PCM_ADD(audioreach/subgraph-stream-capture.m4, FRONTEND_DAI_MULTIMEDIA3,
	`S16_LE', 48000, 48000, 2, 2,
	0x00004003, 0x00004003, 0x00006020, `110000')

DEVICE_SG_ADD(audioreach/subgraph-device-codec-dma-capture.m4, `TX_CODEC_DMA_TX_3', TX_CODEC_DMA_TX_3,
	`S16_LE', 48000, 48000, 2, 2,
	LPAIF_INTF_TYPE_RXTX, CODEC_INTF_IDX_TX3, 0, DATA_FORMAT_FIXED_POINT,
	0x00004009, 0x00004009, 0x00006090)

STREAM_DEVICE_CAPTURE_MIXER(FRONTEND_DAI_MULTIMEDIA3, ``TX_CODEC_DMA_TX_3'')
STREAM_DEVICE_CAPTURE_ROUTE(FRONTEND_DAI_MULTIMEDIA3, ``MultiMedia3 Mixer'', ``TX_CODEC_DMA_TX_3, device120.logger1'')

DEVICE_SG_ADD(audioreach/subgraph-device-display-port-playback.m4, `DISPLAY_PORT_RX_0', DISPLAY_PORT_RX_0,
	`S24_LE', 48000, 48000, 2, 2,
	0, 0, 0, DATA_FORMAT_FIXED_POINT,
	0x00004011, 0x00004011, 0x00006120, `DISPLAY_PORT_RX_0')

STREAM_DEVICE_PLAYBACK_MIXER(DISPLAY_PORT_RX_0, ``DISPLAY_PORT_RX_0'', ``MultiMedia2'')
STREAM_DEVICE_PLAYBACK_ROUTE(DISPLAY_PORT_RX_0, ``DISPLAY_PORT_RX_0 Audio Mixer'', ``MultiMedia2, stream1.logger1'')

# Secondary TDM RX subgraph (0x4010) and folded VI-Sense subgraph (0x4012)
# joined by Control Link 0x00007001: SKTune_RX (0x6104:0x80000000) <->
# SKTune_VI (0x6111:0x80000000), intent 0x08001231 (Erhai_20250730_V16 ACDB
# SG 0xb0000002 <-> SG 0xb00000d5; not yet cross-checked against
# OPD2413_11.C.34_1340_202607031844). Declared once on 0x4010: repeating the
# same control_link_id on 0x4012 is skipped by audioreach_parse_cl_tokens()
# (idr_find on control_links_idr), while declaring a different link ID would
# be summed by audioreach_alloc_graph_pkt() and leave param_size oversized
# after audioreach_populate_graph() deduplicates the peer pair.
define(`NAME_PREFIX', `device40') dnl
AR_CONTROL_LINK(1, 0x00007001, 0x00006104, 0x80000000, 0x00006111, 0x80000000, 0x08001231, 0, 0, 0)
AR_SUBGRAPH_CONTROL_LINK(1, SECONDARY_TDM_RX_0, 0x00004010,
	APM_SG_PERF_MODE_LOW_LATENCY, APM_SUB_GRAPH_DIRECTION_TX, APM_SUB_GRAPH_SID_AUDIO_PLAYBACK)
# Stack sizes (32768 below, 16384 for 0x4012) are unprofiled headroom above the
# 8192 baseline for the SKTune Pre/MFC/RX and TDM_TX/VI containers.
AR_CONTAINER(1, 0x00004010, APM_CONTAINER_TYPE_ID_GC, 32768,
	APM_CONT_GRAPH_POS_STREAM, APM_PROC_DOMAIN_ID_ADSP)
AR_MODULE_LOG(1, 1, 1, 0x00006100, 1, 1, 1, 2, 0x000019ab, 1, 0, 0x00006103)
AR_MODULE_SKTUNE_PRE(1, 1, 1, 0x00006103, 0x00006101)
AR_MODULE_MFC_CFG(1, 1, 1, 0x00006101, 1, 1, 1, 2, 0x00006104)
AR_MODULE_SKTUNE_RX(1, 1, 1, 0x00006104, 0x00006102)
AR_MODULE_TDM_RX(1, 1, 1, 0x00006102, LPAIF_INTF_TYPE_LPAIF, I2S_INTF_TYPE_SECONDARY,
	DATA_FORMAT_FIXED_POINT, 0xff, 8, 32, 2, 1, 1, 0, 0, 0, `Secondary TDM0')

# Folded VI-Sense capture subgraph (0x4012) inside SECONDARY_TDM_RX_0:
# TDM_TX (0x6110, lane_mask=1 = SD0/DIN, sync/oe flags matching the stock
# Secondary TDM0 bus config; not yet cross-checked against C.34) ->
# SKTune_VI (0x6111). DIRECTION_RX / POS_STREAM diverge from upstream capture
# macros (DIRECTION_TX / GLOBAL_DEV) and should be cross-checked against C.34
# SG 0xb00000d5.
AR_SUBGRAPH(2, SECONDARY_TDM_RX_0, 0x00004012,
	APM_SG_PERF_MODE_LOW_LATENCY, APM_SUB_GRAPH_DIRECTION_RX, APM_SUB_GRAPH_SID_AUDIO_RECORD)
AR_CONTAINER(2, 0x00004012, APM_CONTAINER_TYPE_ID_GC, 16384,
	APM_CONT_GRAPH_POS_STREAM, APM_PROC_DOMAIN_ID_ADSP)
AR_MODULE_TDM_TX_CFG(1, 2, 2, 0x00006110, LPAIF_INTF_TYPE_LPAIF, I2S_INTF_TYPE_SECONDARY,
	DATA_FORMAT_FIXED_POINT, 0xff, 8, 32, 1, 1, 1, 0, 0, 0, 0x00006111)
AR_MODULE_SKTUNE_VI(1, 2, 2, 0x00006111)

# 8x2 PARAM_ID_CHMIXER_COEFF (Q14) using the kernel's default channel maps
# (2ch: FL FR = 1 2; 8ch: FL FR LFE FC LS RS LB RB = 1 2 6 3 4 5 8 9):
# even slots = L, odd slots = R (padded to 8-byte alignment).
SectionData."device40.mfc1_cfg" {
	words "0x00000060, 0x01001006, 0x00000000, 0x00000000,
		0x00006101, 0x0800101f, 0x0000003c, 0x00000000,
		0x00000001, 0x00020008,
		0x00020001, 0x00030006, 0x00050004, 0x00090008,
		0x00020001,
		0x00004000, 0x40000000,
		0x00004000, 0x40000000,
		0x00004000, 0x40000000,
		0x00004000, 0x40000000,
		0x00000000"
}

# Stock TDM_SOURCE VI channel map copied verbatim from vendor_sun_mtp_acdb_cal.acdb
# (Erhai_20250730_V16, SG 0xb00000d5; IID=0x6110, PID=0x0800108a, 18 B -> 24 B;
# why 0x35 is omitted is undocumented by the vendor; not yet cross-checked
# against OPD2413_11.C.34_1340_202607031844):
# 8 channels: 0x30, 0x31, 0x32, 0x33, 0x34, 0x36, 0x37, 0x38.
# Vendor array header (16 B) + param header (16 B) + payload (24 B) = 56 B (0x38).
SectionData."device40.tdm_tx1_cfg" {
	words "0x00000038, 0x01001006, 0x00000000, 0x00000000,
		0x00006110, 0x0800108a, 0x00000012, 0x00000000,
		0x00300008, 0x00320031, 0x00340033, 0x00370036,
		0x00000038, 0x00000000"
}

# Stock ColorOS SKTune RX metadata (vendor_sun_mtp_acdb_cal.acdb,
# Erhai_20250730_V16, SG 0xb0000002, CKV 0; vendor-internal field semantics
# undocumented; not yet cross-checked against OPD2413_11.C.34_1340_202607031844):
#   PID 0x10013d30 (8 B): { 0x0001a888, 0x006ddd00 }
#   PID 0x10013d48 (4 B, padded to 8 B): { 3 }
# Vendor array header (16 B) + param1 (24 B) + param2 (24 B) = 64 B (0x40).
SectionData."device40.sktune_rx1_cfg" {
	words "0x00000040, 0x01001006, 0x00000000, 0x00000000,
		0x00006104, 0x10013d30, 0x00000008, 0x00000000,
		0x0001a888, 0x006ddd00,
		0x00006104, 0x10013d48, 0x00000004, 0x00000000,
		0x00000003, 0x00000000"
}

SectionGraph."Secondary TDM0 Hardware Graph" {
	index "1"
	lines [
		"device40.logger1, , Secondary TDM0 Audio Mixer"
		"device40.sktune_pre1, , device40.logger1"
		"device40.mfc1, , device40.sktune_pre1"
		"device40.sktune_rx1, , device40.mfc1"
		"device40.tdm_rx1, , device40.sktune_rx1"
		"Secondary TDM0 Playback, , device40.tdm_rx1"
		"device40.sktune_vi1, , device40.tdm_tx1"
	]
}
STREAM_DEVICE_PLAYBACK_MIXER(SECONDARY_TDM_RX_0, ``Secondary TDM0'', ``MultiMedia1'')
STREAM_DEVICE_PLAYBACK_ROUTE(SECONDARY_TDM_RX_0, ``Secondary TDM0 Audio Mixer'', ``MultiMedia1, stream0.logger1'')
