from clocks import *

outputSTL = False

if 'show_object' not in globals():
    #don't output STL when we're in cadquery editor
    outputSTL = True
    def show_object(*args, **kwargs):
        pass


clock_name= "wall_clock_58_cuckoo"
clock_out_dir= "out"
gear_style=GearStyle.ROUNDED_ARMS5

escapement = AnchorEscapement.get_with_optimal_pallets(teeth=40, drop_deg=2, wheel_thick=2.5, anchor_thick=8)

going_power = PocketChainWheel2(chain=REGULA_8_DAY_1_2MM_CHAIN, max_diameter=25, power_clockwise=False, loose_on_rod=False, no_ratchet=True)
strike_power = PocketChainWheel2(ratchet_thick=6, chain=REGULA_8_DAY_1_2MM_CHAIN, max_diameter=25, power_clockwise=False, loose_on_rod=True)


going_train = GoingTrain(pendulum_period=1.25, wheels=3, escapement=escapement, powered_wheels=1, runtime_hours=7.5 * 24, powered_wheel=going_power, max_weight_drop=1200, use_pulley=True)

# going_train.calculate_ratios(module_reduction=1.0, max_wheel_teeth=130)
going_train.set_ratios([[96, 10], [75, 10]])

going_train.calculate_powered_wheel_ratios()

# going_train.set_powered_wheel_ratios([[93, 10]])



going_train.generate_arbors_dicts([
    {
        #chain sprocket
        "wheel_thick": 4,
        "style": gear_style,
        "pinion_at_front": True,
        "rod_diameter": 4,
        "module": WheelPinionPair.module_size_for_lantern_pinion_trundle_diameter(1.5, leaves=going_train.chain_wheel_ratios[0][1]),
    },
    {
        #centre wheel
        "wheel_thick": 3,
        "style": gear_style,
        "pinion_at_front": True,
        "pinion_type": PinionType.LANTERN,
        "rod_diameter": 3,
        "module": 1.0,
        "pinion_thick": 8,
    },
    {
        #second wheel
        "wheel_thick": 2.5,
        "style": gear_style,
        "pinion_type": PinionType.PLASTIC,
        "rod_diameter": 3,
        "module": 1.0,
        "pinion_thick": 7,
        "end_cap_thick": 0
    },
    {
        #escape wheel
        "wheel_thick": 2.5,
        "style": gear_style,
        "pinion_type": PinionType.PLASTIC,
        "rod_diameter": 3,
        "pinion_thick": 6.5,
        "end_cap_thick": 0
    },
])

motion_works = MotionWorks(extra_height=10, style=gear_style, thick=3, compensate_loose_arbor=False, compact=True, inset_at_base=MotionWorks.STANDARD_INSET_DEPTH)

motion_works.calculate_size(arbor_distance=30)

motion_works_angle_deg=270

pendulum = Pendulum(bob_d=60, bob_thick=15, hand_avoider_inner_d=100) # shouldn't need hand avoider when using final plate idea

dial=None
pillar_style = PillarStyle.CLASSIC
plaque = None

pendulum_fixing = ColletFixingPendulumWithBeatSettingThinner()

gear_train_layout = GearLayout2D.get_old_gear_train_layout(going_train, GearTrainLayout.COMPACT)

plates = SimpleWallClockPlates(going_train, motion_works, name=clock_name, dial=dial, plate_thick=6, layer_thick=0.2, pendulum_sticks_out=12,back_plate_from_wall=30,
                                motion_works_angle_deg=motion_works_angle_deg, pillar_style=pillar_style,
                                second_hand=False, standoff_pillars_separate=True, plaque=plaque, endshake=1,
                          gear_train_layout=gear_train_layout, pendulum_fixing=pendulum_fixing, pendulum_at_front=False)

hand_style = HandStyle.SWORD
hands = Hands(style=hand_style, minute_fixing="square", minute_fixing_d1=motion_works.get_minute_hand_square_size(), hourfixing_d=motion_works.get_hour_hand_hole_d(),
                  length=100, thick=motion_works.minute_hand_slot_height, outline=1, outline_same_as_body=False, chunky=True, include_seconds_hand=False)

assembly = Assembly(plates, hands=hands, time_seconds=30, pendulum=pendulum, name=clock_name)

if not outputSTL:
    assembly.show_clock(show_object)
else:
    assembly.get_BOM().export(clock_out_dir)
