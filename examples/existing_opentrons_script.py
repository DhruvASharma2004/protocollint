# A hand-written Flex protocol with a hidden overflow bug: 3 x 150 uL into a 360 uL well.
from opentrons import protocol_api

metadata = {"protocolName": "Hand-written ELISA wash prep"}
requirements = {"robotType": "Flex", "apiLevel": "2.19"}


def run(ctx: protocol_api.ProtocolContext):
    trash = ctx.load_trash_bin("A3")
    tips = ctx.load_labware("opentrons_flex_96_tiprack_200ul", "A2")
    res = ctx.load_labware("nest_12_reservoir_15ml", "B1", label="buffers")
    plate = ctx.load_labware("corning_96_wellplate_360ul_flat", "C1", label="ELISA plate")
    p = ctx.load_instrument("flex_1channel_1000", "left", tip_racks=[tips])
    wash = ctx.define_liquid(name="wash buffer", description="PBS-T", display_color="#4E79A7")
    res["A1"].load_liquid(liquid=wash, volume=10000)

    p.transfer(150, res["A1"], [plate["A1"], plate["A2"], plate["A3"]], new_tip="always")
    p.transfer(150, res["A1"], [plate["A1"], plate["A2"], plate["A3"]], new_tip="always")
    p.transfer(150, res["A1"], [plate["A1"], plate["A2"], plate["A3"]], new_tip="always")
    for col in plate.columns()[3:6]:
        p.transfer(100, res["A1"], col, new_tip="once")
