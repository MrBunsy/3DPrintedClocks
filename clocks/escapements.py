'''
Copyright Luke Wallin 2023

This source describes Open Hardware and is licensed under the CERN-OHL-S v2.

You may redistribute and modify this source and make products using it under
the terms of the CERN-OHL-S v2 or any later version (https://ohwr.org/cern_ohl_s_v2.txt).

This source is distributed WITHOUT ANY EXPRESS OR IMPLIED WARRANTY,
INCLUDING OF MERCHANTABILITY, SATISFACTORY QUALITY AND FITNESS FOR A
PARTICULAR PURPOSE. Please see the CERN-OHL-S v2 for applicable conditions.

Source location: https://github.com/MrBunsy/3DPrintedClocks

As per CERN-OHL-S v2 section 4, should you produce hardware based on this
source, You must where practicable maintain the Source Location visible
on the external case of the clock or other products you make using this
source.
'''
import math

import numpy as np
import os

from .types import *

from .utility import *
from .gearing import *
import cadquery as cq

from cadquery import exporters

class AnchorEscapement:

    @staticmethod
    def get_with_optimal_pallets(teeth=30, drop_deg=2, type=EscapementType.DEADBEAT, lock_deg=2, anchor_teeth=None, force_diameter=False, style=AnchorStyle.CURVED_MATCHING_WHEEL, diameter=100,
                                 **kwargs):
        '''
        Good drops: 3 with 30 teeth, 1.5 with 40 teeth
        Generate an anchor with pallets at 45 degrees, based only on the number of teeth and desired drop
        anchor_teeth - number of teeth the anchor spans, default a quarter

        lift is the angle of pendulum swing, in degrees

        drop is the rotation of the escape wheel between the teeth engaging the pallets - this is lost energy
        from the weight/spring.

        Lock "is the distance which the pallet has moved inside of the pitch circle of the escape wheel before being struck by the escape wheel tooth." (The Modern Clock)
        We add lock to the design by changing the position of the pallets

        WARNING does NOT guarantee that this will not jam - that's up to you to provide enough drop! Merely finds the most efficient anchor for a given drop

        TODO binary search instead? not sure if it's worth it since this is fast

        '''
        # if anchor_teeth is None:
        #     anchor_teeth = floor(teeth / 4) + 0.5

        best_average_error = 1000
        best_lift = -1
        example_anchor = AnchorEscapement(teeth=teeth, anchor_teeth=anchor_teeth)
        anchor_span_angle = example_anchor.wheel_angle
        #the most efficient angles - at 45 degree to direction of travel of tooth at intersection
        entry_ideal_angle_deg = rad_to_deg(anchor_span_angle/2) - 45
        exit_ideal_angle_deg = rad_to_deg(anchor_span_angle / 2) + 45

        print(f"entry_ideal_angle_deg: {entry_ideal_angle_deg} exit_ideal_angle_deg:{exit_ideal_angle_deg}")

        for test_lift in np.linspace(1,6,100):
            test_anchor = AnchorEscapement(teeth=teeth, type=type, lift=test_lift, drop=drop_deg, lock=lock_deg, diameter=diameter, force_diameter=force_diameter, anchor_teeth=anchor_teeth)
            test_anchor.get_anchor_2d()
            # print(test_anchor.pallet_angles)
            # print(rad_to_deg(test_anchor.pallet_angles[0]), rad_to_deg(test_anchor.pallet_angles[1]))
            diff = rad_to_deg(test_anchor.pallet_angles[0] - test_anchor.pallet_angles[1])

            #entry pallet degrees off horizontal
            entry_error = abs(entry_ideal_angle_deg - rad_to_deg(test_anchor.pallet_angles[0]))
            #exit pallet degrees off vertical
            exit_error = abs(-exit_ideal_angle_deg - rad_to_deg(test_anchor.pallet_angles[1]))
            right_angle_error = abs(90 - diff)

            average_error = sum([entry_error, exit_error, right_angle_error])/3
            if average_error < best_average_error:
                best_average_error = average_error
                best_lift = test_lift
            # print(f"lift {test_lift} error {average_error:.2f}")# {rad_to_deg(test_anchor.pallet_angles[0]):.2f} {rad_to_deg(test_anchor.pallet_angles[1]):.2f} diff {diff:.2f}

        if best_lift < 0:
            raise RuntimeError("Unable to calculate good anchor")
        best_anchor = AnchorEscapement(teeth=teeth, type=type, lift=best_lift, drop=drop_deg, lock=lock_deg, style=style, diameter=diameter, force_diameter=force_diameter,
                                       anchor_teeth=anchor_teeth, **kwargs)
        print(f"lift {best_lift:.2f} drop {drop_deg:.2f} teeth {teeth} entry angle {rad_to_deg(best_anchor.pallet_angles[0]):.1f}deg exit angle {-rad_to_deg(best_anchor.pallet_angles[1]):.1f}deg")
        return best_anchor



    def __init__(self, teeth=30, diameter=100, anchor_teeth=None, type=EscapementType.DEADBEAT, lift=4, drop=2, run=10, lock=2,
                 tooth_height_fraction=0.2, tooth_tip_angle=5, tooth_base_angle=4, wheel_thick=3, force_diameter=False, anchor_thick=12,
                 style=AnchorStyle.STRAIGHT, arbor_d=3):
        '''
        originally: toothHeightFraction=0.2, toothTipAngle=9, toothBaseAngle=5.4
        This whole class needs a tidy up, there's a lot of dead code in here (recoil doesn't work anymore). The anchor STL is now primarily generated through the Arbour class
        because it ended up being more elegant to treat the anchor as the last arbour in the clock.



        Roughly following Mark Headrick's Clock and Watch Escapement Mechanics.
        Also from reading of The Modern Clock
        Type: "recoil", "deadbeat"

        Choose recoil for the first attempt as it's supposedly more reliable (even if less accurate) and should have less wear on the teeth, since
        most of the side of the tooth is in contact, rather than just the tip

        "With the recoil escapements, there is no need to adjust for lock, only drop" Escapment Mechanics

        lift is the angle of pendulum swing, in degrees

        drop is the rotation of the escape wheel between the teeth engaging the pallets - this is lost energy
        from the weight/spring. However it seems to be required in a real clock. I *think* this is why some clocks are louder than others
        I think this should be used to dictate exact anchor angle?

        Lock "is the distance which the pallet has moved inside of the pitch circle of the escape wheel before being struck by the escape wheel tooth." (The Modern Clock)
        We add lock to the design by changing the position of the pallets
        The length and shape of the teeth will dictate the maximum lock achievable without clashing

        run is how much the anchor continues to move towards the centre of the escape wheel after locking (or in the recoil, how much it recoils) in degrees
        only makes sense for deadbeat
        Run is basically controlled by the weight/spring - it's how much power goes in. The value here is maximum run - the shape of the anchor

        Assumes clockwise and lets ArborForPlate tidy it up if not

        anchorTeeth can override the size of teh anchor - by default we cover 1/4 of the teeth between the pallets to

        '''

        #if true, do not allow the gear train to override the diameter. The default is that the escape wheel size is adjusted to fit best.
        self.force_diameter = force_diameter

        #change the appearance of the anchor, doesn't affect function
        self.style = style

        self.lift_deg = lift
        self.half_lift = 0.5 * deg_to_rad(lift)
        self.lift = deg_to_rad(lift)
        #meet the Escapement interface
        self.escaping_arc = self.lift

        self.drop_deg= drop
        self.drop = deg_to_rad(drop)

        self.lock_deg = lock
        self.lock=deg_to_rad(lock)

        #to fine tune the teeth, the defaults work well with 30 teeth
        self.tooth_tip_angle=deg_to_rad(tooth_tip_angle)
        self.tooth_base_angle=deg_to_rad(tooth_base_angle)

        self.run_deg = run
        self.run = deg_to_rad(run)

        self.teeth = teeth
        self.tooth_height_fraction = tooth_height_fraction


        #it can't print a sharp tip, instead of the previous bodge with a different height for printing and letting the slicer do it, do it ourselves
        self.tooth_tip_width=1

        self.type = type
        # this anchor is split into more than one printed part. not sure best way to handle this?
        self.split = False

        if anchor_teeth is None:
            # if type == "recoil":
            #     self.anchorTeeth = floor(self.teeth/4)+0.5
            # else:
            #     #very much TODO
            self.anchor_teeth = floor(self.teeth / 4) + 0.5
        else:
            self.anchor_teeth = anchor_teeth

        # angle that encompases the teeth the anchor encompases
        self.wheel_angle = math.pi * 2 * self.anchor_teeth / self.teeth



        self.arbor_d = arbor_d
        self.anchor_thick = anchor_thick
        self.wheel_thick = wheel_thick

        self.pallet_angles = []

        self.centre_r = self.arbor_d * 2


        #calculated in calcGeometry() which is called from set_diameter
        self.largest_anchor_r = -1

        # calculates things like tooth height from diameter, also recalculates the maths
        self.set_diameter(diameter, force=True)
    def get_BOM_for_combining_with_arbor(self):
        '''
        returns a BOM which will be combined with the arbor BOM, instead of a subcomponent
        '''
        return BillOfMaterials("Anchor")
    def get_BOM(self):
        # for adding as a subcomponent
        return None
    def calc_geometry(self):
        '''
        calculate all the relevant maths for dimensions
        TODO use vectors for any future changes
        '''
        self.anchor_centre = (0, self.anchor_centre_distance)
        self.wheel_centre = (0, 0)

        arm_thick = self.diameter * 0.05
        if self.type == EscapementType.RECOIL:
            arm_thick*=1.5
        # aprox
        mid_entry_palet = polar(math.pi + self.wheel_angle / 2, self.radius)
        arm_length = Vector.from_tuple(mid_entry_palet).subtract(Vector.from_tuple(self.anchor_centre)).length()
        arm_thick_angle = arm_thick / arm_length

        # angle of the arms holding the pallets - doesn't affect performance of escapement unless arc is really large (and then the arms crash into the teeth). I think...
        deadbeat_angle = self.run  # math.pi*0.05

        # for calculating the positions of the straight arms - this isn't quite right, but works
        if self.style == AnchorStyle.STRAIGHT:
            self.anchor_centre_bottom = (0, self.anchor_centre_distance - (arm_thick / 2) / sin(self.anchor_angle / 2))
            self.anchor_centre_top = (0, self.anchor_centre_distance + (arm_thick / 2) / sin(self.anchor_angle / 2))
        else:
            self.anchor_centre_bottom = (0, self.anchor_centre_distance - self.centre_r)
            self.anchor_centre_top = (0, self.anchor_centre_distance + self.centre_r)

        if self.type == EscapementType.RECOIL:
            self.bottom_arm_r = self.anchor_centre_distance - self.centre_r
            self.top_arm_r = self.bottom_arm_r + arm_thick

        # from the anchor centre, the length of the pallets determines how wide the pendulum will swing (the lift)
        palletLengthAngle = self.lift
        # from the scape wheel, this is the angle of the pallet thickness. For a perfect clock it's half the tooth angle,
        # but we must subtract drop (the angle the escape wheel spins before coming back into contact with the anchor)
        palletThickAngle = self.tooth_angle / 2 - self.drop

        anchorToEntryPalletCentreAngle = math.pi * 1.5 - self.anchor_angle / 2 + self.lock / 2
        anchorToExitPalletCentreAngle = math.pi * 1.5 + self.anchor_angle / 2 - self.lock / 2
        wheelToEntryPalletCentreAngle = math.pi / 2 + self.wheel_angle / 2
        wheelToExitPalletCentreAngle = math.pi / 2 - self.wheel_angle / 2

        # =========== entry pallet ============
        entryPalletStartLineFromAnchor = Line(self.anchor_centre, anchorToEntryPalletCentreAngle - palletLengthAngle / 2)
        entryPalletEndLineFromAnchor = Line(self.anchor_centre, anchorToEntryPalletCentreAngle + palletLengthAngle / 2)

        entryPalletStartLineFromWheel = Line(self.wheel_centre, wheelToEntryPalletCentreAngle + palletThickAngle / 2)
        entryPalletEndLineFromWheel = Line(self.wheel_centre, wheelToEntryPalletCentreAngle - palletThickAngle / 2)

        self.entry_pallet_start_pos = entryPalletStartLineFromAnchor.intersection(entryPalletStartLineFromWheel)
        self.entry_pallet_end_pos = entryPalletEndLineFromAnchor.intersection(entryPalletEndLineFromWheel)

        if self.type == EscapementType.RECOIL:
            #extend the start outwards
            self.entry_pallet_line = Line(self.entry_pallet_end_pos, another_point=self.entry_pallet_start_pos)
            # self.entry_pallet_length = distance_between_two_points(self.entry_pallet_start_pos, self.entry_pallet_end_pos)*5
            # self.entry_pallet_start_pos = np_to_set(np.add(self.entry_pallet_end_pos, np.multiply(self.entry_pallet_line.dir, self.entry_pallet_length)))
            self.entry_pallet_start_pos = self.entry_pallet_line.intersection_with_circle(self.wheel_centre, self.top_arm_r, line_length=self.diameter*4)[0]

        # =========== exit pallet ============
        exitPalletStartLineFromAnchor = Line(self.anchor_centre, anchorToExitPalletCentreAngle + palletLengthAngle / 2)
        exitPalletEndLineFromAnchor = Line(self.anchor_centre, anchorToExitPalletCentreAngle - palletLengthAngle / 2)

        exitPalletStartLineFromWheel = Line(self.wheel_centre, wheelToExitPalletCentreAngle + palletThickAngle / 2)
        exitPalletEndLineFromWheel = Line(self.wheel_centre, wheelToExitPalletCentreAngle - palletThickAngle / 2)

        self.exit_pallet_start_pos = exitPalletStartLineFromAnchor.intersection(exitPalletStartLineFromWheel)
        self.exit_pallet_end_pos = exitPalletEndLineFromAnchor.intersection(exitPalletEndLineFromWheel)
        
        if self.type == EscapementType.RECOIL:
            #extend the start outwards
            self.exit_pallet_line = Line(self.exit_pallet_end_pos, another_point=self.exit_pallet_start_pos)
            # self.exit_pallet_length = distance_between_two_points(self.exit_pallet_start_pos, self.exit_pallet_end_pos)*5
            # self.exit_pallet_start_pos = np_to_set(np.add(self.exit_pallet_end_pos, np.multiply(self.exit_pallet_line.dir, self.exit_pallet_length)))
            self.exit_pallet_start_pos = self.exit_pallet_line.intersection_with_circle(self.wheel_centre, self.bottom_arm_r, line_length=self.diameter * 4)[0]

        # ========== pallet angles ==========

        entryPalletDifference = np.subtract(self.entry_pallet_end_pos, self.entry_pallet_start_pos)
        exitPalletDifference = np.subtract(self.exit_pallet_end_pos, self.exit_pallet_start_pos)

        self.pallet_angles = [math.atan2(entryPalletDifference[1], entryPalletDifference[0]), math.atan2(exitPalletDifference[1], exitPalletDifference[0])]

        # ========== points on the anchor (generally assumes deadbeat) =========

        # distance of the end of the entry pallet from the anchor centre
        self.entry_pallet_end_r = np.linalg.norm(np.subtract(self.entry_pallet_end_pos, self.anchor_centre))
        self.entry_pallet_start_r = np.linalg.norm(np.subtract(self.entry_pallet_start_pos, self.anchor_centre))
        self.inner_left_point = tuple(np.add(polar(math.pi * 1.5 - self.anchor_angle / 2 - palletLengthAngle / 2 - deadbeat_angle, self.entry_pallet_end_r), self.anchor_centre))
        self.arm_thick_angle_entry = arm_thick / self.entry_pallet_end_r
        self.outer_left_point = tuple(np.add(polar(math.pi * 1.5 - self.anchor_angle / 2 - palletLengthAngle / 2 - self.arm_thick_angle_entry - deadbeat_angle, self.entry_pallet_start_r), self.anchor_centre))

        self.exit_pallet_end_r = np.linalg.norm(np.subtract(self.exit_pallet_end_pos, self.anchor_centre))
        self.exit_pallet_start_r = np.linalg.norm(np.subtract(self.exit_pallet_start_pos, self.anchor_centre))
        self.inner_right_point = tuple(np.add(polar(math.pi * 1.5 + self.anchor_angle / 2 + palletLengthAngle / 2 + deadbeat_angle, self.exit_pallet_start_r), self.anchor_centre))
        self.arm_thick_angle_exit = arm_thick / self.exit_pallet_end_r
        self.outer_right_point = tuple(np.add(polar(math.pi * 1.5 + self.anchor_angle / 2 + palletLengthAngle / 2 + deadbeat_angle + self.arm_thick_angle_exit, self.exit_pallet_end_r), self.anchor_centre))
        if self.type == EscapementType.RECOIL:
            wheel_to_exit_pallet_end = Line(self.wheel_centre, another_point=self.exit_pallet_end_pos)
            self.outer_right_point = polar(math.atan2(self.exit_pallet_end_pos[1], self.exit_pallet_end_pos[0]), self.top_arm_r)
            self.outer_left_point = self.entry_pallet_start_pos
            self.inner_left_point = polar(math.atan2(self.entry_pallet_end_pos[1], self.entry_pallet_end_pos[0]), self.bottom_arm_r)
            self.inner_right_point = self.exit_pallet_start_pos



        self.largest_anchor_r = max(self.entry_pallet_start_r, self.exit_pallet_end_r)


        if self.type == EscapementType.DEADBEAT:
            if self.style == AnchorStyle.CURVED:
                # calculate the radii of the curved bits
                # sagitta (from wikipedia)
                # innerLeft and innerRight aren't quite parallel - inner right is slightly lower. I think this is expected as I don't attempt to keep inner radii the same
                s = self.anchor_centre_bottom[1] - self.inner_right_point[1]
                l = self.inner_right_point[0] - self.inner_left_point[0]
                self.bottom_arm_r = s / 2 + l ** 2 / (8 * s)
                self.top_arm_r = self.bottom_arm_r + arm_thick
            elif self.style == AnchorStyle.CURVED_MATCHING_WHEEL:
                self.bottom_arm_r = np.linalg.norm(self.inner_right_point)
                # check to see if the arm will intersect the centre circle enough and make it thicker if not
                self.top_arm_r = self.bottom_arm_r + arm_thick




    def get_anchor_arbor_d(self):
        return self.arbor_d

    def get_anchor_thick(self):
        return self.anchor_thick

    def get_wheel_thick(self):
        return self.wheel_thick

    def get_wheel_base_to_anchor_base_z(self):
        '''
        REturn Z change between the bottom of the wheel and the bottom of the anchor
        '''
        return -(self.get_anchor_thick() - self.wheel_thick)/2

    def get_distance_beteen_arbors(self):
        return self.anchor_centre_distance


    def set_diameter_from_anchor_distance(self, anchor_distance, force=False):
        '''
        anchor_centre_distance = self.radius / math.cos(self.wheel_angle / 2)

        self.anchor_centre_distance = anchor_centre_distance

        d = r/cos(angle/2)
        r = d*cos(angle/2)
        '''
        radius = anchor_distance * math.cos(self.wheel_angle/2)

        self.set_diameter(radius*2, force=force)



    def set_diameter(self, diameter, force=False):


        if self.force_diameter and not force:
            #diameter has been set manually, so don't override it unless we're forcing it because this is being used internally by this object
            return

        self.diameter = diameter
        # self.anchourDiameter=anchourDiameter

        self.inner_diameter = diameter * (1 - self.tooth_height_fraction)

        self.radius = self.diameter / 2

        self.inner_radius = self.inner_diameter / 2

        self.tooth_height = self.diameter / 2 - self.inner_radius
        # *8.36/7 worked for a diameter of about 82mm, it's not enough at about 60mm
        # self.printedToothHeight = self.toothHeight+1.4#*8.36/7
        # print("tooth height", self.toothHeight)

        # a tooth height of 8.36 gets printed to about 7mm

        # angle on teh wheel between teeth, not angle the tooth leans at
        self.tooth_angle = math.pi * 2 / self.teeth

        '''
        The anchor will span anchor_teeth (which is where wheel_angle comes from)
        draw a tangent at each end of the wheel_angle and where those tangents meet is the pivot point of the anchor. 
        A greater number of anchor teeth therefore results in an anchor with a pivot point further away
        '''

        # height from centre of escape wheel to anchor pinion - assuming this is at the point the tangents (from the wheelangle on the escape wheel teeth) meet
        anchor_centre_distance = self.radius / math.cos(self.wheel_angle / 2)

        self.anchor_centre_distance = anchor_centre_distance

        self.anchor_angle = math.pi - self.wheel_angle

        self.anchor_top_thick_base = (self.anchor_centre_distance - self.radius) * 0.6
        self.anchor_top_thick_mid = (self.anchor_centre_distance - self.radius) * 0.1
        self.anchor_top_thick_top = (self.anchor_centre_distance - self.radius) * 0.75

        #recalculate the maths
        self.calc_geometry()
    
    def get_anchor_2d(self):
        '''
        Old design works, but is a bit lopsided and I'm not sure it's that efficient.
        I'm also convinced I have a neater idea:

        Draw lines from the anchor centre for the lift angles
        draw lines from the scape wheel centre for the run angles (or rather, tooth angle minus run)
        draw the entry and exit pallets using the intersections of these lines

        draw the rest of the anchor depending on if it's recoil or deadbeat
        NOTE - only deadbeat works at the moment, but since it's wonderfully reliable I don't see the need to revisit recoil
        update - toying with polishing the pallets and recoil has easier shapes to polish

        As a side effect, this function sets self.pallet_angles. TODO refactor to perform all the maths elsewhere

        '''

        # if self.type == EscapementType.RECOIL:
        #     #just in case I ever want this again?
        #     return self.get_anchor_2d_old()

        anchor = cq.Workplane("XY").tag("anchorbase")

        

        '''
        note - the locking faces are not equidistant (entryPalletStartR != exitPalletStartR). I don't know how necessary this actually is
        the current design clearly works, although I'm not certain that the escape wheel rotates the same amount with a 'tick' as a 'tock'.
        I'm also not convinced it's worth the effort - the current design works reliably and keeps as reasonable time as I would expect without temperature compensation
        save this for a rainy day?

        abbeyclock: "If the pallets were modified to make them with equidistant lock, the locking faces would be drawn on the same circle.
        However, the pendulum would receive unequal impulses in each direction. A pallet with equidistant drop could also be designed, but it has no practical application in horology."
        http://www.abbeyclock.com/aeb9.html
        
        So, in short, this is fine. equidistant lock is only required for watches according to abbeyclock (swiss or pin levers, I'm assuming) 
        
        
        
        other note:
        from Title: On the Mathematical Theory and Practical Defects of Clock Escapements, with a Description of a New Escapement; and some Observations connected with the same Subjects, on the Construction of other Parts of Clocks for Astronomical and Scientific Purposes
Authors: Mackenzie Bloxam, J.
Journal: Memoirs of the Royal Astronomical Society, Vol. 22, p.103

        "Hence the pendulum must be nearer to its vetical poisition, or position of rest, when the impulse begins, than when it ends;"
        So the impulse should be given when the pendulum is vertical, which I think I knew already but hadn't thought about. I think that means I should be adjusting lock more carefully?
        
        Given that these are never going to be precision regulators, I think I can be happy enough with reliable and semi-accurate.
        
        '''

        # entry pallet
        anchor = anchor.moveTo(self.entry_pallet_end_pos[0], self.entry_pallet_end_pos[1]).lineTo(self.entry_pallet_start_pos[0], self.entry_pallet_start_pos[1])

        if self.type == EscapementType.DEADBEAT:
            anchor = anchor.radiusArc(self.outer_left_point, self.entry_pallet_end_r + 0.01)


        if self.style == AnchorStyle.STRAIGHT:
            #just temp - need proper arm and centre
            anchor = anchor.lineTo(self.anchor_centre_top[0], self.anchor_centre_top[1]).lineTo(self.outer_right_point[0], self.outer_right_point[1])
        elif self.style in [AnchorStyle.CURVED, AnchorStyle.CURVED_MATCHING_WHEEL]:
            anchor = anchor.radiusArc(self.outer_right_point, self.top_arm_r)


        if self.type == EscapementType.DEADBEAT:
            anchor = anchor.radiusArc(self.exit_pallet_end_pos, self.exit_pallet_end_r)
        elif self.type == EscapementType.RECOIL:
            anchor = anchor.lineTo(self.exit_pallet_end_pos[0], self.exit_pallet_end_pos[1])

        anchor = anchor.lineTo(self.exit_pallet_start_pos[0], self.exit_pallet_start_pos[1])

        if self.type == EscapementType.DEADBEAT:
            anchor = anchor.radiusArc(self.inner_right_point, -self.exit_pallet_start_r)

        if self.style == AnchorStyle.STRAIGHT:
            anchor = anchor.lineTo(self.anchor_centre_bottom[0], self.anchor_centre_bottom[1]).lineTo(self.inner_left_point[0], self.inner_left_point[1])
        elif self.style in [AnchorStyle.CURVED, AnchorStyle.CURVED_MATCHING_WHEEL]:
            anchor = anchor.radiusArc(self.inner_left_point, -self.bottom_arm_r)

        if self.type == EscapementType.DEADBEAT:
            anchor = anchor.radiusArc(self.entry_pallet_end_pos, -self.entry_pallet_end_r)


        anchor = anchor.close()

        return anchor

    def get_anchor_2d_old(self):
        '''
        Worked, but more by fluke than design, didn't properly take into account lift, drop and run
        '''
        anchor = cq.Workplane("XY").tag("anchorbase")

        centreRadius = self.diameter * 0.09

        #TODO, what should this be for most efficiency?
        #currently bodged in order to get enough drop to be reliable
        entryPalletAngle=deg_to_rad(12)
        exitPalletAngle= -math.pi / 2 - deg_to_rad(12)#entryPalletAngle






        #distance from anchor pinion to the nominal point the anchor meets the escape wheel
        x = math.sqrt(math.pow(self.anchor_centre_distance,2) - math.pow(self.radius,2))

        #the point on the anchor swing that intersects the escape wheel tooth tip circle
        entryPoint = (math.cos(math.pi / 2 + self.wheel_angle / 2) * self.radius, math.sin(+math.pi / 2 + self.wheel_angle / 2) * self.radius)

        # entrySideDiameter = anchor_centre_distance - entryPoint[1]

        #how far the entry pallet extends into the escape wheel (along the angle of entryPalletAngle)
        liftExtension = x * math.sin(self.half_lift) / math.sin(math.pi - self.half_lift - entryPalletAngle - self.wheel_angle / 2)

        # arbitary, just needs to be long enough to contain recoil and lift
        entryPalletLength = liftExtension*3

        # #crude aprox
        # liftExtension2 = math.sin(self.halfLift)*x
        #
        # print(liftExtension)
        # print(liftExtension2)

        # liftExtension = 100

        entryPalletTip = (entryPoint[0] + math.cos(entryPalletAngle)*liftExtension, entryPoint[1] - math.sin(entryPalletAngle)*liftExtension)

        entryPalletEnd = (entryPalletTip[0] - math.cos(entryPalletAngle)* entryPalletLength, entryPalletTip[1] + math.sin(entryPalletAngle) * entryPalletLength)

        exitPalletMiddle = ( -entryPoint[0], entryPoint[1])

        # #try and calculate the actual run
        #
        # #when the tooth is resting on the entryPoint, where is the entry pallet tip?
        # entryPalletEndFromAnchorCentre = np.subtract(entryPalletEnd,[0,self.anchor_centre_distance])


        # anchor = anchor.moveTo(entryPoint[0], entryPoint[1])
        # anchor = anchor.moveTo(entryPalletTip[0], entryPalletTip[1])

        #just assuming this is the same as entry is *nearly* but not quite right
        exitPalletTip=(exitPalletMiddle[0]+liftExtension*math.cos(exitPalletAngle), exitPalletMiddle[1]+liftExtension*math.sin(exitPalletAngle) )
        exitPalletEnd=(exitPalletMiddle[0]-(liftExtension + entryPalletLength)*math.cos(exitPalletAngle), exitPalletMiddle[1]-(liftExtension + entryPalletLength)*math.sin(exitPalletAngle))


        endOfEntryPalletAngle = deg_to_rad(35) # math.pi + wheelAngle/2 +
        endOfExitPalletAngle = deg_to_rad(45)

        h = self.anchor_centre_distance - self.anchor_top_thick_base - entryPalletTip[1]

        innerLeft = (entryPalletTip[0] - h*math.tan(endOfEntryPalletAngle), entryPoint[1] + h)
        innerRight = (exitPalletTip[0], innerLeft[1])


        h2 = self.anchor_centre_distance - self.anchor_top_thick_mid - exitPalletTip[1]
        farRight = (exitPalletTip[0] + h2*math.tan(endOfExitPalletAngle), exitPalletTip[1] + h2)
        farLeft = (-(exitPalletTip[0] + h2*math.tan(endOfExitPalletAngle)), exitPalletTip[1] + h2)



        top = (0, self.anchor_centre_distance + self.anchor_top_thick_top)
        topRight = (centreRadius, self.anchor_centre_distance )
        topLeft =  (-centreRadius, self.anchor_centre_distance )


        # anchor = anchor.lineTo(innerLeft[0], innerLeft[1]).lineTo(innerRight[0], innerRight[1]).lineTo(exitPalletTip[0], exitPalletTip[1])
        #
        # anchor = anchor.lineTo(farRight[0], farRight[1]).lineTo(top[0], top[1]).lineTo(farLeft[0], farLeft[1])

        # anchor = anchor.tangentArcPoint(entryPalletEnd, relative=False)
        # anchor = anchor.sagittaArc(entryPalletEnd, (farLeft[0] - entryPalletEnd[0])*1.75)
           #.lineTo(entryPalletEnd[0], entryPalletEnd[1])

        anchor = anchor.moveTo(entryPalletTip[0], entryPalletTip[1]).lineTo(entryPalletEnd[0],entryPalletEnd[1]).tangentArcPoint(farLeft,relative=False)

        #making the anchor a bit smaller
        # anchor = anchor.lineTo(top[0], top[1])
        anchor = anchor.lineTo(topLeft[0], topLeft[1]).radiusArc(topRight, centreRadius+0.1)

        anchor = anchor.lineTo(farRight[0], farRight[1]).lineTo(exitPalletTip[0], exitPalletTip[1]).lineTo(exitPalletEnd[0],exitPalletEnd[1]).lineTo(innerRight[0], innerRight[1])

        anchor = anchor.lineTo(innerLeft[0], innerLeft[1])

        anchor = anchor.close()

        return anchor

    def get_anchor_3d(self, thick=15, hole_d=2, clockwise=True):

        anchor = self.get_anchor_2d()

        # cylinder around the rod
        cylinder = cq.Workplane("XY").moveTo(0, self.anchor_centre_distance).circle(self.centre_r).extrude(thick)

        if self.style == AnchorStyle.CURVED_MATCHING_WHEEL:
            if self.anchor_centre_distance > self.bottom_arm_r + hole_d/2 + 1:
                #cut out anything from that cylinder that might go inside the anchor (if there's enough material available for the hole - not true for small tooth spans)
                cylinder = cylinder.cut(cq.Workplane("XY").circle(self.bottom_arm_r).extrude(thick))

        anchor = anchor.union(cylinder)
        
        if self.style == AnchorStyle.CURVED_MATCHING_WHEEL:
            #beef this up a bit
            
            
            pillar = cq.Workplane("XY").moveTo(0, self.anchor_centre_distance/2).rect(self.centre_r*2, self.anchor_centre_distance).extrude(thick)
            pillar = pillar.cut(cq.Workplane("XY").circle(self.bottom_arm_r).extrude(thick))
            
            anchor = anchor.union(pillar)
            

        anchor = anchor.extrude(thick)

        if not clockwise:
            anchor = anchor.mirror("YZ", (0,0,0))

        # new plan: don't cut a hole and leave that for ArborForPlate
        # anchor = anchor.faces(">Z").workplane().moveTo(0,self.anchor_centre_distance).circle(hole_d / 2).cutThruAll()

        return anchor

    def get_anchor(self):
        '''
        compliant with the new escapement interface (now the grasshopper also exists)

        positioned so it is hinged around (0,0)
        '''
        return self.get_anchor_3d(thick = self.anchor_thick, hole_d=self.arbor_d, clockwise=True).translate((0, -self.anchor_centre_distance, 0))

    def get_anchor_max_r(self):
        '''
        #for anything that needs to avoid the sides/bottom of the anchor - anythign that needs to avoid the top just needs to avoid the self.centre_r
        '''
        return self.largest_anchor_r
        # return self.arbourD*2

    def get_wheel_inner_r(self):
        return self.inner_radius

    def get_wheel_2d(self):
        '''
        Return a 2D version of the wheel, assuming clockwise rotation.
        '''

        self.diameter = self.diameter# + (self.printed_tooth_height - self.tooth_height) * 2

        dA = -math.pi*2/self.teeth
        tooth_tip_arc_angle = self.tooth_tip_width / self.diameter

        if self.type == EscapementType.RECOIL:
            #based on the angle of the tooth being 20deg, but I want to calculate everyting in angles from the cetnre of the wheel
            #lazily assume arc along edge of inner wheel is a straight line
            # toothAngle = math.pi*20/180
            # toothTipAngle = 0
            # toothBaseAngle = -math.atan(math.tan(toothAngle) * self.tooth_height / self.inner_radius)
            tooth_tip_angle = self.tooth_tip_angle
            tooth_base_angle = self.tooth_base_angle
            dA*=-1
        elif self.type in [EscapementType.DEADBEAT]:
            #done entirely by eye rather than working out the maths to adapt the book's geometry.
            tooth_tip_angle = -self.tooth_tip_angle#-math.pi*0.05
            tooth_base_angle = -self.tooth_base_angle#-math.pi*0.03
            tooth_tip_arc_angle*=-1
        elif self.type in [EscapementType.BROCOT]:
            '''
            This needs a little explaination - I want the "front" edge of the tooth to be exactly radial (if that's the word for sticking straight out) from the wheel
            but since this needs the tooth tip taking into account for the current code, I'm doing it internally here and so the BrocotEscapement class only needs
            to set tooth_tip_angle
            '''
            tooth_tip_angle = - self.tooth_tip_angle
            tooth_base_angle = -self.tooth_tip_angle - tooth_tip_arc_angle
            tooth_tip_arc_angle *= -1

        # print("tooth tip angle: {} tooth base angle: {}".format(radToDeg(toothTipAngle), radToDeg(toothBaseAngle)))

        wheel = cq.Workplane("XY").moveTo(self.inner_radius, 0)

        for i in range(self.teeth):
            angle = dA*i
            tip_pos_start = (math.cos(angle+tooth_tip_angle)*self.diameter/2, math.sin(angle+tooth_tip_angle)*self.diameter/2)
            tip_pos_end = (math.cos(angle + tooth_tip_angle + tooth_tip_arc_angle) * self.diameter / 2, math.sin(angle + tooth_tip_angle + tooth_tip_arc_angle) * self.diameter / 2)
            nextbase_pos = (math.cos(angle+dA) * self.inner_radius, math.sin(angle + dA) * self.inner_radius)
            end_pos = (math.cos(angle+tooth_base_angle) * self.inner_radius, math.sin(angle + tooth_base_angle) * self.inner_radius)
            # print(tipPos)
            # wheel = wheel.lineTo(0,tipPos[1])
            r = self.inner_diameter/2
            if dA > 0:
                r*=-1
            wheel = wheel.lineTo(tip_pos_start[0], tip_pos_start[1]).lineTo(tip_pos_end[0], tip_pos_end[1]).lineTo(end_pos[0],end_pos[1]).radiusArc(nextbase_pos, r)
            # wheel = wheel.lineTo(tipPosStart[0], tipPosStart[1]).lineTo(tipPosEnd[0], tipPosEnd[1]).radiusArc(nextbasePos, -self.toothHeight)

        wheel = wheel.close()

        #rotate so a tooth is at 0deg on the edge of the entry pallet (makes animations of the escapement easier)
        wheel = wheel.rotate((0,0,0), (0,0,1), rad_to_deg(-tooth_tip_angle - tooth_tip_arc_angle))

        return wheel
    def get_wheel_max_r(self):
        return self.diameter/2

    def get_wheel(self, thick=-1):
        if thick < 0:
            thick = self.wheel_thick
        return self.get_wheel_2d().extrude(thick)

    def get_assembled(self, anchor_angle_deg = 0, wheel_angle_deg=0, distance_fudge_mm=0):
        return self.get_anchor().rotate((0,0,0),(0,0,1), anchor_angle_deg).translate((0,self.anchor_centre_distance + distance_fudge_mm)).add(self.get_wheel().rotate((0,0,0),(0,0,1), wheel_angle_deg))

    def get_test_rig(self, holeD=3, tall=4):
        #simple rig to place both parts on and check they actually work
        holeD=holeD*0.85

        height = self.anchor_centre_distance+holeD
        width = holeD

        testrig = cq.Workplane("XY").rect(width,height).extrude(3).faces(">Z").workplane().pushPoints([(0,self.anchor_centre_distance/2),(0,-self.anchor_centre_distance/2)]).circle(holeD/2).extrude(tall).translate([0,self.anchor_centre_distance/2,0])

        return testrig

def getSpanner(size=4, thick=4, handle_length=150):
    '''
    DEPRECATED - was an attempt to allow setting the beat, but wasn't good enough and now beat setting is done by bending hte pendulum
    Get a spanner for adjusting the anchor or pendulum fixing
    spannerBitThick is 4 by default
    centred on teh bit that turns
    '''
    
    sizeWithWiggle = size + 0.2

    strengthWidth = size*1.5
    armSize = strengthWidth# + size/2

    spanner = cq.Workplane("XY").moveTo(-sizeWithWiggle/2,sizeWithWiggle/2).line(-strengthWidth,0).line(0,-size - strengthWidth).line(strengthWidth*2 + sizeWithWiggle, 0).line(0, (strengthWidth + size) - armSize)\
        .line(handle_length,0).line(0,armSize).lineTo(sizeWithWiggle/2,sizeWithWiggle/2).line(0,-sizeWithWiggle).line(-sizeWithWiggle,0).close().extrude(thick)

    return spanner

class BrocotEscapment(AnchorEscapement):
    '''
    A special case of an anchor using semi-circular rubies for pallets
    '''

    #available to buy from cousins
    RUBY_DIAMETERS = [1.83, 1.9, 2.0, 2.15, 2.25, 2.35, 2.5, 3.0]
    RUBY_LENGTH = 6


    def __init__(self, teeth=30, diameter=-1, wheel_thick=2, lift=4, drop=2, lock=2, use_rubies=True, arbor_d=3, anchor_teeth=-1, style=AnchorStyle.CURVED_MATCHING_WHEEL):
        self.use_rubies = use_rubies
        if anchor_teeth < 0:
            # increasing number of anchor teeth to increase distance between anchor pivot and escape wheel - entirely for cosmetic purposes given the brocot is usually on teh front of the clock
            anchor_teeth = math.floor(teeth / 3) + 0.5
        super().__init__(teeth=teeth, diameter=100 if diameter < 0 else diameter, anchor_teeth=anchor_teeth, type=EscapementType.BROCOT, lift=lift, drop=drop, run=10, lock=lock,
                         tooth_height_fraction=0.2, tooth_tip_angle=4, wheel_thick=wheel_thick, force_diameter=diameter >= 0, anchor_thick=3,
                         style=style, arbor_d=arbor_d)

    def get_BOM_for_combining_with_arbor(self):
        bom = super().get_BOM_for_combining_with_arbor()

        bom.add_item(BillOfMaterials.Item(f"Ruby semi-circular pallet stone {self.pallet_r*2:.2f}mm diameter", quantity=2))

        bom.assembly_instructions +="Push the ruby stones into the holes TODO how to line them up!"

        return bom

    def get_wheel_base_to_anchor_base_z(self):
        #TODO
        return self.wheel_thick - self.RUBY_LENGTH

    def calc_geometry(self):
        super().calc_geometry()

        #calculate what radius the brocot pallet stones need to be. My plan is to support 3D printed or real stones (cousins sell them)

        entry_pallet_start_dir = Line(self.anchor_centre, another_point=self.entry_pallet_start_pos)
        entry_pallet_end_dir = Line(self.anchor_centre, another_point=self.entry_pallet_end_pos)
        entry_pallet_start_distance = get_distance_between_two_points(self.anchor_centre, self.entry_pallet_start_pos)
        entry_pallet_end_distance = get_distance_between_two_points(self.anchor_centre, self.entry_pallet_end_pos)
        entry_pallet_end_distance_along_line = np.dot(entry_pallet_start_dir.dir, np.subtract(self.entry_pallet_end_pos,self.anchor_centre))
        self.entry_pallet_r = abs(entry_pallet_start_distance - entry_pallet_end_distance_along_line)

        entry_pallet_centre = average_of_two_points(self.entry_pallet_start_pos, self.entry_pallet_end_pos)
        entry_pallet_centre_dir = Line(self.anchor_centre, another_point=entry_pallet_centre)
        entry_pallet_centre_distance = get_distance_between_two_points(self.anchor_centre, entry_pallet_centre)

        exit_pallet_start_dir = Line(self.anchor_centre, another_point=self.exit_pallet_start_pos)
        exit_pallet_end_dir = Line(self.anchor_centre, another_point=self.exit_pallet_end_pos)
        exit_pallet_start_distance = get_distance_between_two_points(self.anchor_centre, self.exit_pallet_start_pos)
        exit_pallet_end_distance = get_distance_between_two_points(self.anchor_centre, self.exit_pallet_end_pos)
        exit_pallet_distance_along_line = np.dot(exit_pallet_start_dir.dir, np.subtract(self.exit_pallet_end_pos, self.anchor_centre))
        self.exit_pallet_r = abs(exit_pallet_start_distance - exit_pallet_distance_along_line)

        exit_pallet_centre = average_of_two_points(self.exit_pallet_start_pos, self.exit_pallet_end_pos)
        exit_pallet_centre_dir = Line(self.anchor_centre, another_point=exit_pallet_centre)
        exit_pallet_centre_distance = get_distance_between_two_points(self.anchor_centre, exit_pallet_centre)

        print("entry_pallet_r: {}, exit_pallet_r:{}".format(self.entry_pallet_r, self.exit_pallet_r))

        max_pallet_r = min(self.exit_pallet_r, self.exit_pallet_r)
        self.pallet_r = max_pallet_r
        if self.use_rubies:
            for diameter in self.RUBY_DIAMETERS:
                if diameter < max_pallet_r*2:
                    self.pallet_r = diameter/2

        print("using pallet radius of {}".format(self.pallet_r))

        #this results in pallet stones that are too far apart!
        # self.entry_pallet_stone_centre = np_to_set(np.add(self.anchor_centre, np.multiply(entry_pallet_start_dir.dir, entry_pallet_start_distance - self.pallet_r)))
        # self.exit_pallet_stone_centre = np_to_set(np.add(self.anchor_centre, np.multiply(exit_pallet_start_dir.dir, exit_pallet_start_distance + self.pallet_r)))
        #aiming instead for the round side of the stone to be in the centre of the pallet
        # self.entry_pallet_stone_centre = np_to_set(np.add(self.anchor_centre, np.multiply(entry_pallet_centre_dir.dir, entry_pallet_centre_distance - self.pallet_r)))
        # self.exit_pallet_stone_centre = np_to_set(np.add(self.anchor_centre, np.multiply(exit_pallet_centre_dir.dir, exit_pallet_centre_distance + self.pallet_r)))

        self.entry_pallet_stone_centre = np_to_set(np.add(self.anchor_centre, np.multiply(entry_pallet_centre_dir.dir, entry_pallet_end_distance)))
        self.exit_pallet_stone_centre = np_to_set(np.add(self.anchor_centre, np.multiply(exit_pallet_centre_dir.dir, exit_pallet_end_distance)))

    def get_anchor(self):
        # cylinder around the rod
        anchor = cq.Workplane("XY").moveTo(0, self.anchor_centre_distance).circle(self.centre_r).extrude(self.anchor_thick)

        if self.style == AnchorStyle.FANCY_BROCOT:
            ruby_holder_outer_r = self.pallet_r+2.5
            ruby_distance = get_distance_between_two_points(self.entry_pallet_stone_centre, self.exit_pallet_stone_centre)
            split_arm_r = ruby_distance/2

            split_arm_wide = self.radius*0.1
            split_arm_from_ruby_holder = 0.5

            # curved_arms = cq.Workplane("XY").moveTo()

            for pos in [self.entry_pallet_stone_centre, self.exit_pallet_stone_centre]:
                anchor = anchor.union(cq.Workplane("XY").circle(ruby_holder_outer_r).circle(self.pallet_r).extrude(self.anchor_thick).translate(pos))

                curved_arm = cq.Workplane("XY").circle(split_arm_r).circle(split_arm_r-split_arm_wide).extrude(self.anchor_thick).translate((pos[0], pos[1] + ruby_holder_outer_r + split_arm_r + split_arm_from_ruby_holder))

                anchor = anchor.union(curved_arm)

        else:
            arm_wide = self.pallet_r*2 + 4

            distance_to_entry = get_distance_between_two_points(self.wheel_centre, self.entry_pallet_stone_centre)
            distance_to_exit = get_distance_between_two_points(self.wheel_centre, self.exit_pallet_stone_centre)
            arm_radius = (distance_to_entry + distance_to_exit)/2

            anchor = anchor.union(get_stroke_arc(self.exit_pallet_stone_centre, self.entry_pallet_stone_centre, arm_radius, wide=arm_wide, thick=self.anchor_thick, style=StrokeStyle.ROUND))

            # stone_holder_r = self.pallet_r*2.5
            #stone holders
            # for stone_pos in [self.entry_pallet_stone_centre, self.exit_pallet_stone_centre]:
            #     #TODO exactly how much space needed to press stones into PETG?
            #     # anchor = anchor.union(cq.Workplane("XY").moveTo(stone_pos[0], stone_pos[1]).circle(arm_wide/2).circle(self.pallet_r).extrude(self.anchor_thick))

            anchor = anchor.faces(">Z").workplane().pushPoints([self.entry_pallet_stone_centre, self.exit_pallet_stone_centre]).circle(self.pallet_r).cutThruAll()

            pillar = cq.Workplane("XY").moveTo(0, self.anchor_centre_distance / 2).rect(self.centre_r * 2, self.anchor_centre_distance).extrude(self.anchor_thick)
            pillar = pillar.cut(cq.Workplane("XY").circle(arm_radius).extrude(self.anchor_thick))

            anchor = anchor.union(pillar)
        anchor = anchor.faces(">Z").workplane().moveTo(0, self.anchor_centre_distance).circle(self.arbor_d / 2).cutThruAll()

        return anchor.translate((0, -self.anchor_centre_distance, 0))

class SilentAnchorEscapement(AnchorEscapement):
    '''
    Silent escapement using cord/gut instead of teeth on the escape wheel
    Unfinished
    '''
    def __init__(self, teeth=30, diameter=100, anchor_teeth=None, type=EscapementType.DEADBEAT, lift=4, drop=2, run=10, lock=2,
            force_diameter=False, style=AnchorStyle.CURVED_MATCHING_WHEEL, arbor_d=3, cord_thick=0.8):

        self.disc_thick = 2
        anchor_thick = 3

        wheel_thick = self.disc_thick*2 + anchor_thick + 3
        self.cord_thick = cord_thick
        self.disc_extra = 1

        super().__init__(teeth=teeth, diameter=diameter, anchor_teeth=anchor_teeth, type=type, lift=lift, drop=drop, run=run, lock=lock, force_diameter=force_diameter, style=style, arbor_d=arbor_d,
                         wheel_thick=wheel_thick, anchor_thick=anchor_thick)


    def get_disc(self):
        disc = cq.Workplane("XY").circle(self.radius + self.disc_extra).extrude(self.disc_thick)

        cutter = cq.Workplane("XY")
        angle_diff = math.pi*2/self.teeth
        for tooth in range(self.teeth):
            angle = tooth * angle_diff
            cutter =  cutter.add(get_stroke_line([polar(angle, self.radius), polar(angle, self.radius + self.disc_extra)], thick=self.disc_thick, wide=self.cord_thick))
        disc = disc.cut(cutter)

        return disc

    def get_wheel(self, pinion_side=True):
        '''

        '''
        wheel = self.get_disc()

        return wheel



class PinPalletOneSidedAnchorEscapement(AnchorEscapement):
    '''
    Much smaller rods than the brocot, so requires different shaped escape wheel teeth
    original plan was this would have a one-sided anchor with pins sticking out, but I've never printed it
    I think instead I'd rather have a version which is the same as the silent, but without the holes going all the way through.
    that way I can be sure pins won't bend, and easily press fit it together
    '''
    def __init__(self, teeth=30, diameter=100, anchor_teeth=None, type=EscapementType.DEADBEAT, lift=4, drop=2, run=10, lock=2,
                 force_diameter=False, style=AnchorStyle.CURVED_MATCHING_WHEEL, arbor_d=3, pin_diameter=1.0, anchor_thick=5, wheel_thick=3, pin_length=10,
                 account_for_pin_diameter_in_drop=False):

        self.pin_diameter = pin_diameter
        self.pin_hole_diameter = self.pin_diameter
        #how much pin sticks out the front (or size of gap for silent)
        self.pin_length = pin_length

        #aprox
        if account_for_pin_diameter_in_drop:
            pin_arc_angle = pin_diameter*0.5/(diameter/2)
            #add extra drop to take into account the size of the pin
            #pretty sure this is actually wrong
            drop += rad_to_deg(pin_arc_angle)
            #probably need to do something similar for lift?


        #anchor_thick just thickness of base, assuming twice that when pin is involved TODO
        #curved arm with the pins/wire
        self.arm_wide = self.pin_diameter * 2 + 4#min(self.pin_diameter * 2 + 4, self.centre_r * 2)
        #arm from arbor to teh curved arm

        super().__init__(teeth=teeth, diameter=diameter, anchor_teeth=anchor_teeth, type=type, lift=lift, drop=drop, run=run, lock=lock, force_diameter=force_diameter, style=style, arbor_d=arbor_d,
                         wheel_thick=wheel_thick, anchor_thick=anchor_thick)

        self.main_arm_wide = self.centre_r * 2

        self.type = EscapementType.PIN_PALLET




    def calc_geometry(self):
        super().calc_geometry()

        tooth_start_angle = math.atan2(self.entry_pallet_start_pos[1], self.entry_pallet_start_pos[0])
        tooth_end_angle = math.atan2(self.entry_pallet_end_pos[1], self.entry_pallet_end_pos[0])
        self.tooth_tip_angle = abs(tooth_start_angle - tooth_end_angle)

        #not certain this is correct, will see how it looks
        self.entry_pin_pos = get_average_of_points([self.entry_pallet_start_pos, self.entry_pallet_end_pos])
        self.exit_pin_pos = get_average_of_points([self.exit_pallet_start_pos, self.exit_pallet_end_pos])

        self.entry_pin_r = np.linalg.norm(np.subtract(self.entry_pin_pos, self.anchor_centre))
        self.exit_pin_r = np.linalg.norm(np.subtract(self.exit_pin_pos, self.anchor_centre))

        self.largest_anchor_r = max(self.entry_pin_r, self.exit_pin_r) + self.arm_wide / 2
        self.wheel_max_r = get_distance_between_two_points(self.entry_pallet_start_pos, (0,0))





    def get_wheel_base_to_anchor_base_z(self):
        #TODO
        return self.wheel_thick - self.anchor_thick*2

    def get_wheel_2d(self):
        '''

        '''

        start_distance = get_distance_between_two_points(self.entry_pallet_start_pos, (0,0))
        end_distance = get_distance_between_two_points(self.entry_pallet_end_pos, (0,0))
        #this doesn't take into account the thickness of the pin
        end_distance_from_anchor = get_distance_between_two_points(self.entry_pallet_end_pos, self.anchor_centre)

        points = get_circle_intersections((0,0), self.inner_radius, self.anchor_centre, end_distance_from_anchor)
        inner_circle_intersection = points[0] if points[0][0] < points[1][0] else points[1]

        end_points_angle = math.atan2(self.entry_pallet_end_pos[1], self.entry_pallet_end_pos[0])
        inner_circle_intersection_angle = math.atan2(inner_circle_intersection[1], inner_circle_intersection[0])
        inner_circle_intersection_relative_angle = inner_circle_intersection_angle - end_points_angle

        wheel = cq.Workplane("XY").moveTo(self.inner_radius, 0)

        for tooth in range(self.teeth):
            #building clockwise so we match up wit hstart and end of pallets, even though the angles will be going -ve
            start_angle = -tooth * math.pi*2/self.teeth
            end_angle = start_angle - self.tooth_tip_angle

            next_start_angle = start_angle - self.tooth_angle
            next_start_pos = polar(next_start_angle, self.inner_radius)

            pallet_start_pos = polar(start_angle, start_distance)
            pallet_end_pos = polar(end_angle, end_distance)


            wheel = wheel.lineTo(pallet_start_pos[0], pallet_start_pos[1]).lineTo(pallet_end_pos[0], pallet_end_pos[1])

            inner = polar(end_angle, self.inner_radius)
            # temp with straight lines
            # wheel = wheel.lineTo(inner[0], inner[1]).radiusArc(next_start_pos, self.inner_radius)
            curve_end = polar(end_angle + inner_circle_intersection_relative_angle, self.inner_radius)
            #this curve will be correct for entry and wrong for exit - is it best to go straight to get nearly-deadbeat for both?
            # wheel = wheel.radiusArc(curve_end, -end_distance_from_anchor)
            straight_line_end = polar(end_angle, self.inner_radius)
            wheel = wheel.lineTo(straight_line_end[0],straight_line_end[1])

            wheel = wheel.radiusArc(next_start_pos, self.inner_radius)


        wheel = wheel.close()#.extrude(self.wheel_thick)


        return wheel

    def get_wheel(self, thick=-1):
        if thick < 0:
            thick = self.wheel_thick
        return self.get_wheel_2d().extrude(thick)

    def get_anchor(self, cut_holes=True):
        print("PinPalletAnchorEscapement anchor")
        '''
                stolen from brocot
                '''
        # cylinder around the rod
        anchor = cq.Workplane("XY").moveTo(0, self.anchor_centre_distance).circle(self.centre_r).extrude(self.anchor_thick)

        arm_wide = min(self.pin_diameter * 2 + 4, self.centre_r * 2)

        distance_to_entry = get_distance_between_two_points(self.wheel_centre, self.entry_pin_pos)
        distance_to_exit = get_distance_between_two_points(self.wheel_centre, self.exit_pin_pos)
        arm_radius = (distance_to_entry + distance_to_exit) / 2

        anchor = anchor.union(get_stroke_arc(self.exit_pin_pos, self.entry_pin_pos, arm_radius, wide=arm_wide, thick=self.anchor_thick, style=StrokeStyle.ROUND))

        if cut_holes:
            anchor = anchor.faces(">Z").workplane().pushPoints([self.entry_pin_pos, self.exit_pin_pos]).circle(self.pin_hole_diameter / 2).cutThruAll()

        pillar = cq.Workplane("XY").moveTo(0, self.anchor_centre_distance / 2).rect(self.main_arm_wide, self.anchor_centre_distance).extrude(self.anchor_thick)
        pillar = pillar.cut(cq.Workplane("XY").circle(arm_radius).extrude(self.anchor_thick))
        try:
            anchor = anchor.union(pillar)
        except:
            pass

        # anchor = anchor.faces(">Z").workplane().moveTo(0, self.anchor_centre_distance).circle(self.arbor_d / 2).cutThruAll()

        return anchor.translate((0, -self.anchor_centre_distance, 0))





class SilentPinPalletAnchorEscapement(PinPalletOneSidedAnchorEscapement):

    def __init__(self, gap_size=-1, *args, **kwargs):
        #feeling too lazy to repeat all those args, will see if this is easier to use or not
        super().__init__(*args, **kwargs)
        self.fixing_screws = MachineScrew(metric_thread=2, countersunk=True)
        self.split = True

        self.gap_size=gap_size
        if self.gap_size < 0:
            self.gap_size = self.wheel_thick + 4

    def get_BOM_for_combining_with_arbor(self):
        bom = super().get_BOM_for_combining_with_arbor()
        fixing_screw_length = get_nearest_machine_screw_length(self.get_anchor_thick(), self.fixing_screws)
        bom.add_item(BillOfMaterials.Item(f"{self.fixing_screws} {fixing_screw_length:.0f}mm", purpose="Anchor fixing screws", quantity=1))
        bom.add_item(BillOfMaterials.Item(f"Nylon (or similar) wire {self.pin_diameter:.0f}mm diameter", purpose="Strung between halves of anchor to make a silent pallet", quantity=1))

        bom.assembly_instructions += "Screw both halves of the anchor together and string the wire through the holes."

        return bom
        # self.fixing_screw_pos = (0,-gap_size)
    def get_anchor_thick(self):
        return self.anchor_thick*2 + self.gap_size
    def get_wheel(self, thick=-1):
        wheel = super().get_wheel(thick)
        #this might be irrelevant unless printing with a really tiny nozzle
        wheel = wheel.edges("|Z").fillet(0.03)

        #elephant's foot doesn't seem to work well for the tooth tips, so reducing radius of first layer
        #because otherwise there are little sharp bits I'm worried will cut the thread
        cutter = cq.Workplane("XY").circle(self.wheel_max_r+1).circle(self.wheel_max_r-0.75).extrude(LAYER_THICK)
        #.circle(self.radius-0.35).extrude(LAYER_THICK)

        wheel = wheel.cut(cutter)

        return wheel

    def get_wheel_base_to_anchor_base_z(self):
        '''
        Return Z change between the bottom of the wheel and the bottom of the anchor
        '''
        return -(self.get_anchor_thick() - self.wheel_thick)/2

    def get_anchor(self, bottom_half=True, cut_holes=True):
        print("SilentPinPalletAnchorEscapement anchor")
        #anchor already moved so it's arbor is at 0,0
        anchor = super().get_anchor(cut_holes=cut_holes)
        anchor_to_edge_of_wheel = self.anchor_centre_distance - self.wheel_max_r
        #how far from the tip of the teeth is the edge of the pillar - 1mm is probably fine, just a bit worried about worst case endshake
        pillar_tooth_gap_size = 1.5
        #how far from the edge of the pillar the edge of the screwhole is
        pillar_wall_thick = 2
        #fixing screw will be same distance from teeth as its diameter
        fixing_screw_pos = self.fixing_screw_pos = (0, (-anchor_to_edge_of_wheel + pillar_tooth_gap_size + pillar_wall_thick + self.fixing_screws.metric_thread/2))
        '''
        Assumption: bottom will be attached to the rod which links anchor to the pendulum, so will be printed upside down

        plan: screw in from the bottom without a nut, just using the new self-tapping hole
        '''

        if bottom_half:
            anchor = anchor.cut(
                self.fixing_screws.get_cutter(self_tapping=False, loose=True, ignore_head=False).translate(
                    fixing_screw_pos))
        else:
            pillar = get_stroke_line([(0,0),(fixing_screw_pos[0], fixing_screw_pos[1] + self.main_arm_wide/2 -self.fixing_screws.metric_thread/2 - pillar_wall_thick)], wide=self.main_arm_wide, thick=self.gap_size)
            anchor = anchor.union(pillar.translate((0,0,- self.gap_size)))
            anchor = anchor.cut(
                self.fixing_screws.get_cutter(self_tapping=True, ignore_head=True).translate(fixing_screw_pos).translate((0,0,- self.gap_size)))
        # anchor = anchor.union(cq.Workplane("XY").rect(30,30).extrude(10))
        return anchor

    def get_assembled(self, anchor_angle_deg=0, wheel_angle_deg=0, distance_fudge_mm=0):

        anchor = self.get_anchor(bottom_half=True).add(
            self.get_anchor(bottom_half=False).translate((0, 0, self.gap_size + self.anchor_thick)))

        anchor = anchor.rotate((0, 0, 0), (0, 0, 1), anchor_angle_deg).translate(
            (0, self.anchor_centre_distance + distance_fudge_mm))

        assembly = anchor.add(self.get_wheel().rotate((0, 0, 0), (0, 0, 1), wheel_angle_deg).translate(
            (0, 0, self.anchor_thick + self.gap_size / 2 - self.wheel_thick / 2)))

        return assembly

class PinPalletTwoSidedAnchorEscapement(SilentPinPalletAnchorEscapement):

    def __init__(self,pin_length=-1, *args, **kwargs):
        # feeling too lazy to repeat all those args, will see if this is easier to use or not
        super().__init__(pin_length=pin_length, *args, **kwargs)
        #we have pin_length and gap_size, so we just need to repeat the silent anchor but without the holes all the way through

        max_pin_length = self.anchor_thick*2 + self.gap_size - 3
        if self.pin_length > max_pin_length:
            raise ValueError("Pin length specified is too long to fit")
        if self.pin_length < 0:
            #nearest 2mm
            self.pin_length = max_pin_length - (max_pin_length%2)

        self.pin_end_thick = (self.anchor_thick*2 + self.gap_size - (self.pin_length-1))/2

        #same as in lantern pinion
        self.pin_hole_diameter = self.pin_diameter + 0.4

    def get_anchor(self, bottom_half=True, cut_holes=True):
        z=-self.pin_end_thick
        if bottom_half:
            z = self.pin_end_thick
        anchor = super().get_anchor(bottom_half=bottom_half, cut_holes=False)
        for pos in [self.exit_pin_pos, self.entry_pin_pos]:
            anchor = anchor.cut(cq.Workplane("XY").circle(self.pin_hole_diameter/2).extrude(self.anchor_thick).translate((0, -self.anchor_centre_distance)).translate(pos).translate((0,0,z)))

        return anchor

    def get_BOM_for_combining_with_arbor(self):
        bom = super().get_BOM_for_combining_with_arbor()
        fixing_screw_length = get_nearest_machine_screw_length(self.get_anchor_thick(), self.fixing_screws)
        bom.add_item(BillOfMaterials.Item(f"{self.fixing_screws} {fixing_screw_length:.0f}mm", purpose="Anchor fixing screws", quantity=1))
        bom.add_item(BillOfMaterials.Item(f"Nylon (or similar) wire {self.pin_diameter:.0f}mm diameter", quantity=1), remove=True)

        bom.assembly_instructions += "Screw both halves of the anchor together and string the wire through the holes."

        return bom

class EscapmentInterface:
    '''
    Example of what the rest of the system expects from an escapement

    '''
    def __int__(self):
        self.teeth=None
        self.diameter=None
        self.type = EscapementType.NOT_IMPLEMENTED
        self.escaping_arc = 0
        raise NotImplementedError()

    def setGearTrainInfo(self, escapeWheelDiameter, escapeWheelClockwiseFromPinionSide, escapeWheelClockwise):
        '''
        Once the gear train has been calculated, it needs to provide info to the escapement (mostly used by the anchor escapment, not sure there's anything
        that the grasshopper actually needs to adjust here)
        '''
        raise NotImplementedError()

    def get_distance_beteen_arbors(self):
        '''
        return distance between centre of escape wheel and the centre of the anchor/frame pivot point
        '''
        raise NotImplementedError()

    def get_wheel_thick(self):
        raise NotImplementedError()

    def get_wheel_max_r(self):
        raise NotImplementedError()

    def get_wheel_inner_r(self):
        '''
        Get the radius of the solid bit of the wheel without the teeth
        '''
        raise NotImplementedError()

    def get_anchor_max_r(self):
        raise NotImplementedError()

    def get_anchor_arbor_d(self):
        return 3

    def get_anchor(self):
        return None

    def get_anchor_thick(self):
        return None

    def get_wheel_2d(self):
        '''
        I don't think there's much need to get the 2D version any more, should probably replace with teh 3D version
        '''
        return None

    def get_wheel_base_to_anchor_base_z(self):
        '''
        REturn Z change between the bottom of the wheel and the bottom of the anchor
        '''

    def get_assembled(self, style=GearStyle.HONEYCOMB, centre_on_anchor=False, mid_pendulum_swing=False):
        '''
        TODO how to standardise this between grasshopper and anchor? for now it's going to have different arguments to both
        '''

    # def get3D(self, holeD=0, thick=0, style="HAC", inner_radiusForStyle=-1):
    #     '''
    #     old bodge, pretend to be a gear wheel and return the wheel
    #     '''
    #     raise NotImplementedError()

class GrasshopperEscapement:

    @classmethod
    def get_harrison_compliant_grasshopper(cls, **kwargs):
        '''
        Return a grasshopper escapement which meets Harrison's stipulations as determined by David Heskin:
        9.75 escaping arc
        seconds pendulum
        mean torque arms 1% of pendulum length
        balanced escaping arcs
        '''
        # if class_type is None:
        #     class_type = GrasshopperEscapement

        #pre-calculated good values for a 9.75 escaping arc
        return cls(escaping_arc_deg=9.75, d= 12.40705997, ax_deg=90.26021004, diameter=130.34329361, **kwargs)


    def __init__(self, pendulum_length_m=getPendulumLength(2), teeth=120, tooth_span=17.5, T=3/2, escaping_arc_deg=9.75,
                 mean_torque_arm_length=-1, d=-1, ax_deg=-1, diameter=-1, acceptableError=0.01, frame_thick=10, wheel_thick=5, pallet_thick=7, screws=None, arbourD=3,
                 loud_checks=False, skip_failed_checks=False, xmas=False, composer_min_distance=0, frame_screw_fixing_min_thick=10, tooth_height =-1):
        '''
        From Computer Aided Design of Harrison Twin Pivot and Twin Balance Grasshopper Escapement Geometries by David Heskin

        T is the torque arm lengths ratio, defaults to harrison's stipulation. The "torque arms" are the length of an arm where the torque is applied to the pendulum by the entry pallet start/end and exit pallet start/end

        the following three can be provided, but if they aren't, will be auto generated within acceptableError:
         - 'ax' is the exit angle, which will just adjusted to control arc
         - 'd' is used in construction of the geometry, adjusted to provide balanced escape arcs
         - 'diameter' of the escape wheel. Automatically generated to provide the correct length mean torque arm

        For the construction of a 3D model (thick means in z direction here):
         - frame_thick: how thick the escapement frame should be, enough to be rigid
         - wheel_thick: how thick the escape wheel should be
         - pallet_thick: how thick the pallet arms should be, aiming for wider than the wheel thickness
         - screws: a MachineScrew to be used for pivot pins and composer stops
         - composer_min_distance: Should the composers be extra far away from the frame? (Useful if the means of mounting the frame is a bit chunky as the entry composer is very close to
         the axis)
         - frame_screw_fixing_min_thick: for a thin frame there may not be much for the screws that are the pivot for the pallet and composer arms, so extend the frame out the back

        All angles are radians unless specifically called `_deg`

        If an escaping arc is provided this will calculate the best 'd' and 'ax' to provide that escaping arc. This is slow, so you can provide pre-calculated d and ax instead

        loud_checks: if true then the geometry checking function will print out everything it is checking
        skip_failed_checks: if true then the geometry checking will just print, rather than assert, failures

        xmas: a special addition to the frame (a star) to make this christmassy
        '''

        self.type = EscapementType.GRASSHOPPER

        self.skip_failed_checks = skip_failed_checks
        self.xmas = xmas

        #TODO work out how this applies to the grasshopper
        self.split = False

        self.pendulum_length=pendulum_length_m*1000
        self.teeth=teeth
        self.tooth_span=tooth_span
        #I don't think there's actually anything to be gained from modifying this
        self.an=deg_to_rad(90)
        self.T=T
        self.mean_torque_arm_length=mean_torque_arm_length
        if self.mean_torque_arm_length < 0:
            #harrison's stipulation, "The mean  torque  arm  should be  one hundredth  of  the pendulum length"
            self.mean_torque_arm_length = self.pendulum_length/100
        # self.escaping_arc_deg=escaping_arc_deg
        self.escaping_arc = deg_to_rad(escaping_arc_deg)

        self.diagrams = []
        self.geometry = {}

        self.frame_thick = frame_thick
        # #for front mounted grasshopper, split the frame into two parts
        # self.frame_back_thick = frame_thick*0.5
        self.wheel_thick = wheel_thick
        self.pallet_thick = pallet_thick
        self.composer_min_distance = composer_min_distance
        self.frame_screw_fixing_min_thick = frame_screw_fixing_min_thick
        #angle from the arm to the nib, from the arm pivot, so the arm stays out the way of the wheel
        self.nib_offset_angle = deg_to_rad(8)
        self.pallet_arm_wide=3
        self.screws = screws
        # only a small sample size it appears that stainless screws and threaded rod are near-as-damnit 3mm (or 2.95) diameter and
        # bright zinc are 2.85
        # so when choosing screws for the composer arms (for the rests) try and use stainless? or at least check they really are 3mm diameter threads
        # so the geometry will be more accurate
        if self.screws is None:
            self.screws = MachineScrew(3)
        self.arbourD=arbourD

        self.frame_wide = self.screws.metric_thread * 2.5
        #I'd like to auto calculate this so the weight screw rests on top of the frame arm, but that can make things very complicated for the entry pallet
        #so, the weight screw will still rest on the frame arm, but the frame arm will adapt its shape to ensure that happens
        self.composer_height=10#7.5
        self.composer_thick=2.5

        #how much z between frame and the start of the composer, to leave space for screws and bits
        self.composer_z_distance_from_frame = WASHER_THICK_M3 + 0.2

        if self.composer_z_distance_from_frame < self.composer_min_distance:
            self.composer_z_distance_from_frame = self.composer_min_distance

        self.loose_on_pivot = 0.5

        #how much space along the threaded rod should be allowed to ensure the composer is loose (total space, half on each side of the pallet arm)
        self.composer_pivot_space = 0.5
        self.composer_arm_wide=self.screws.metric_thread*2.5

        #how much closer to the escape wheel should the composers keep the pallet arms?
        #first test revealed the exit pallet arm needed to be a tiny bit closer.
        #might this be because things are slightly wonky with the escapement out the front? - I'm leaning towards this thought
        #I may be able to make up for this with larger nibs as well (or instead of?)

        #note - first design resulted in the escape wheel arbour drooping down a bit and anchor arbour pointing up a bit (from weight of pendulum)
        # an exit composer fudge of 1mm and increasing the nib sizes made it reliable. However, there was more recoil on the exit side, maybe caused by this fudge?
        #with extra bearing holders (at back for anchor arbour and extended out from for escape arbour) I'm hoping these fudges will no longer be needed
        self.exit_composer_extra_fudge = 0#1
        self.entry_composer_extra_fudge = 0#0.8#0


        self.tooth_angle = math.pi*2/self.teeth

        '''with ax=90
        Iteration 52, testD: 12.220855468769212, errorTest: 1.9317880628477724e-14
        Balanced escaping arc of 9.65deg with d of 12.2209
        
        or with acceptable error = 0.1
        Iteration 6, testD: 12.203125, errorTest: -1.2386825430033e-05
        Balanced escaping arc of 9.64deg with d of 12.2031
        '''

        if ax_deg < 0 or d < 0 or diameter < 0:
            #auto calculate the best settings to get the chosen escaping arc and mean torque arm
            # d, En, Ex = self.balanceEscapingArcs(91, 0.1)
            if ax_deg < 0 and d< 0:
                ax_deg, d, En, Ex = self.chooseEscapingArc(acceptableError=acceptableError)
            elif d < 0 :
                d, En, Ex = self.balanceEscapingArcs(ax_deg, acceptableError)
            print("Balanced escaping arc of {:.4f}deg with d of {:.8f} and ax of {:.8f}".format(rad_to_deg(En), d, ax_deg))
            if diameter < 0:
                diameter, M = self.chooseDiameter(d_deg=d, ax_deg=ax_deg)
                print("Diameter of {:.8f} results in mean torque arm of {:.4f}".format(diameter, M))
            self.diameter = diameter
            self.radius = diameter / 2
        else:
            #all variables provided, just use them
            self.generate_geometry(d_deg=d, ax_deg=ax_deg, diameter=diameter)
            self.diameter = diameter
            self.radius = diameter / 2

        self.checkGeometry(loud=loud_checks)
        self.clockwise = True

        #previously:
        # self.tooth_height = self.radius * 0.1
        self.tooth_height = self.radius * 0.05
        if tooth_height > 0:
            self.tooth_height = tooth_height


    def get_BOM_for_combining_with_arbor(self):
        '''
        returns a BOM which will be combined with the arbor BOM, instead of a subcomponent
        '''

        bom = BillOfMaterials("Anchor")



        return bom
    def get_BOM(self):
        bom = BillOfMaterials("Grashopper Escapement")

        bom.add_printed_parts(self.get_printed_parts())
        bom.assembly_instructions=f"""
TODO add screw lengths to attach commutors and arms to frame
"""

        return bom

    def get_printed_parts(self):
        parts = []
        # parts_dict = self.get_parts_in_situ(leave_out_wheel_and_frame=True)
        # for part in parts_dict:
        #     parts.append(BillOfMaterials.PrintedPart(part, parts_dict[part]))

        parts.append(BillOfMaterials.PrintedPart("entry_pallet_arm", self.getEntryPalletArm()))

        parts.append(BillOfMaterials.PrintedPart("exit_pallet_arm", self.getExitPalletArm()))

        parts.append(BillOfMaterials.PrintedPart("entry_composer", self.getEntryComposer()))

        parts.append(BillOfMaterials.PrintedPart("exit_composer", self.getExitComposer()))

        pivot_extenders = self.get_frame_pivot_arm_extenders()
        if pivot_extenders is not None:
            parts.append(BillOfMaterials.PrintedPart("pivot_extender", pivot_extenders))

        return parts


    def set_diameter(self, diameter):
        '''
        do nothing, we can't readjust the diameter of this escape wheel from teh gear train generation like we can with an anchor
        '''

    def get_distance_beteen_arbors(self):
        return get_distance_between_two_points(self.geometry["Z"], self.geometry["O"])

    def get_wheel_max_r(self):
        return self.diameter/2

    def get_anchor_max_r(self):
        #TODO
        return 10

    def get_anchor_arbor_d(self):
        return self.arbourD

    def chooseDiameter(self, d_deg, ax_deg):
        '''
        Once the escaping arcs are balanced, use this to get the mean torque arm length correct

        linear scaling works fine for this - didn't need a binary search!
        '''
        testD = 100
        En, Ex, M = self.generate_geometry(ax_deg=ax_deg, d_deg=d_deg, diameter=testD)
        MRatio = self.mean_torque_arm_length/M
        diameter = testD * MRatio
        En, Ex, M = self.generate_geometry(ax_deg=ax_deg, d_deg=d_deg, diameter=diameter)
        return diameter, M

    def chooseEscapingArc(self, iterations = 100, acceptableError = 0.1):
        '''
        Fiddle with values of ax (exit angle) and balance the escaping arcs so we can choose what we want the escaping arc to be

        uses same binary search idea as balanceEscapingArcs and getRadiusForPointsOnAnArc

        larger ax values seem to result in larger arcs
        '''

        #use acceptableError larger than zero to speed this up
        minAx=85
        maxAx=95
        testAx_deg=minAx
        d, En, Ex = self.balanceEscapingArcs(testAx_deg, acceptableError)
        errorTest=self.escaping_arc - En
        lastTestAx = 0

        for i in range(iterations):
            print("chooseEscapingArc Iteration {}, testAx: {}, errorTest: {}".format(i,testAx_deg, errorTest))
            if errorTest > 0:
                # ax is too small
                minAx = testAx_deg

            if errorTest < 0:
                # ax is too large
                maxAx = testAx_deg

            if errorTest == 0 or abs(testAx_deg - lastTestAx) <= acceptableError:
                # turns out errorTest == 0 can happen. hurrah for floating point! Sometimes however we don't get to zero, but we can't refine testD anymore
                print("Iteration {}, testAx: {}, errorTest: {}".format(i,testAx_deg, errorTest))
                # print("found after {} iterations".format(i))
                d, En, Ex = self.balanceEscapingArcs(testAx_deg, acceptableError=0)
                break
            lastTestAx = testAx_deg
            testAx_deg = (minAx + maxAx) / 2
            d, En, Ex = self.balanceEscapingArcs(testAx_deg, acceptableError)
            errorTest = self.escaping_arc - En

        return (testAx_deg, d, En, Ex)

    def balanceEscapingArcs(self, ax_deg=90, acceptableError=0, iterations = 100):
        # inspired by getRadiusForPointsOnAnArc, binary search to find best D, which balances the escaping arcs
        # see BALANCING THE ESCAPING ARCS

        minD = 9
        maxD = 14
        testD = minD
        En, Ex, M = self.generate_geometry(testD, ax_deg=ax_deg)
        errorTest = Ex - En
        lastTestD = 0

        for i in range(iterations):
            # print("Iteration {}, testR: {}, errorTest: {}".format(i,testR, errorTest))
            if errorTest < 0:
                # d is too small
                minD = testD

            if errorTest > 0:
                # d is too large
                maxD = testD

            if errorTest == 0 or abs(testD - lastTestD) <= acceptableError:
                # turns out errorTest == 0 can happen. hurrah for floating point! Sometimes however we don't get to zero, but we can't refine testD anymore
                # print("balanceEscapingArcs Iteration {}, testD: {}, errorTest: {}".format(i, testD, errorTest))
                # print("found after {} iterations".format(i))
                break
            lastTestD = testD
            testD = (minD + maxD) / 2
            En, Ex, M = self.generate_geometry(testD, ax_deg=ax_deg)
            errorTest = Ex - En

        return (testD, En, Ex)

    def generate_geometry(self, d_deg=11, ax_deg=90, diameter=152):

        radius = diameter/2
        #default to 90, can adjust to control the arc
        ax = deg_to_rad(ax_deg)

        #these can apparently be arbitrary as the result comes out the same
        active_length_entry_pallet_arm = 10
        active_length_exit_pallet_arm = 7.5

        def circleAt(point, r=0.5, text=None):
            circle = cq.Workplane("XY").moveTo(point[0], point[1]).circle(r)
            if text is not None:
                circle = circle.add(cq.Workplane("XY").text(text, fontsize=r*4, distance=0.1).translate((point[0] + r*2, point[1])))

            return circle

        #escape wheel centred on 0,0
        # ========== STEP ONE ===========

        #[3] At the start of exit impulse, the exit pallet nib locking corner is captured by an escape wheel tooth tip located at point D
        D_start_of_exit_impulse = polar(0, radius)
        line_3 = Line((0,0), another_point=D_start_of_exit_impulse)
        #[4] clockwise by half a tooth angle
        end_of_exit_impulse_angle = -self.tooth_angle/2
        C_end_of_exit_impulse = polar(end_of_exit_impulse_angle, radius)
        line_4 = Line((0,0), another_point=C_end_of_exit_impulse)

        #[5]
        minimum_tooth_space = math.floor(self.tooth_span)
        minimum_tooth_angle = minimum_tooth_space * math.pi*2 / self.teeth
        #I think this is end of the entry impulse?
        K_end_of_entry_impulse = polar(0 + minimum_tooth_angle, radius)
        line_5 = Line((0,0), another_point=K_end_of_entry_impulse)

        #[6]
        maximum_tooth_space = math.ceil(self.tooth_span)
        maxiumum_tooth_angle = maximum_tooth_space*math.pi*2 / self.teeth
        #anticlockwise from end of exit impulse by maximum arc of teeth
        J_angle = end_of_exit_impulse_angle + maxiumum_tooth_angle
        J_start_of_entry_impulse = polar( J_angle, radius)
        line_6 = Line((0,0), another_point=J_start_of_entry_impulse)


        #[7]
        line_7_entry_start_of_impulse_action = Line(J_start_of_entry_impulse, angle= J_angle + math.pi + self.an)

        #[8]
        line_8_exit_pallet_start_line_of_action = Line(D_start_of_exit_impulse, angle = 0 + ax)

        step_one_figure_35 = cq.Workplane("XY").circle(radius)
        step_one_figure_35 = step_one_figure_35.add(line_3.get2D(radius))
        step_one_figure_35 = step_one_figure_35.add(line_4.get2D(radius))
        step_one_figure_35 = step_one_figure_35.add(line_5.get2D(radius))
        step_one_figure_35 = step_one_figure_35.add(line_6.get2D(radius))
        step_one_figure_35 = step_one_figure_35.add(line_7_entry_start_of_impulse_action.get2D())
        step_one_figure_35 = step_one_figure_35.add(line_8_exit_pallet_start_line_of_action.get2D())

        # return step_one_figure_35
        # ============ STEP TWO ============
        #what happened to [9]?


        #[10]
        #arbitary to start with
        d = deg_to_rad(d_deg)
        #I think this will be the centre of the torque arms?
        line_10 = Line([0,0],d)

        #[11]
        # lines_8_and_10_intersect = radial_ten.intersection(line_8_exit_pallet_start_line_of_action)
        # lines_7_and_10_intersect = radial_ten.intersection(line_7_entry_start_of_impulse_action)

        intersection_of_lines_7_and_8 = line_7_entry_start_of_impulse_action.intersection(line_8_exit_pallet_start_line_of_action)

        line_8_downwards = Line(line_8_exit_pallet_start_line_of_action.start, direction=[line_8_exit_pallet_start_line_of_action.dir[0]*-1, line_8_exit_pallet_start_line_of_action.dir[1]*-1])

        average_direction_of_lines_7_and_8 = average_of_two_points(line_7_entry_start_of_impulse_action.dir, line_8_downwards.dir)
        #line 11 bisects the acute angle between lines [7] and [8]
        line_11 = Line(intersection_of_lines_7_and_8, direction=average_direction_of_lines_7_and_8)
        #[12]
        # line_12 = Line(Z, line_7_entry_start_of_impulse_action.get_perpendicular_direction(clockwise=False))

        Z = line_11.intersection(line_10)

        #[12]

        line_12 = Line(Z, direction=line_7_entry_start_of_impulse_action.get_perpendicular_direction(clockwise=False))

        line_12_intersect_line_7_point = line_12.intersection(line_7_entry_start_of_impulse_action)

        line_12_length = get_distance_between_two_points(Z, line_12_intersect_line_7_point)

        circle_13_r = line_12_length

        step_two_figure_36 = step_one_figure_35
        step_two_figure_36 = step_two_figure_36.add(line_10.get2D())
        step_two_figure_36 = step_two_figure_36.add(line_11.get2D())
        step_two_figure_36 = step_two_figure_36.add(line_12.get2D(line_12_length))
        step_two_figure_36 = step_two_figure_36.add(cq.Workplane("XY").moveTo(Z[0], Z[1]).circle(circle_13_r))

        # return step_two_figure_36

        # =========== STEP THREE =========

        #[14]
        circle_14_r = circle_13_r * self.T

        #[15]
        line_15_end_of_entry_impulse = get_preferred_tangent_through_point(Z, circle_14_r, K_end_of_entry_impulse, clockwise=True)

        #[16]
        line_16_end_of_exit_impulse = get_preferred_tangent_through_point(Z, circle_14_r, C_end_of_exit_impulse, clockwise=True)

        step_three_figure_37 = step_two_figure_36
        step_three_figure_37 = step_three_figure_37.add(cq.Workplane("XY").moveTo(Z[0], Z[1]).circle(circle_14_r))
        #hackery: anotherPoint is the tangent point
        step_three_figure_37 = step_three_figure_37.add(line_15_end_of_entry_impulse.get2D(get_distance_between_two_points(line_15_end_of_entry_impulse.start, line_15_end_of_entry_impulse.anotherPoint)))
        step_three_figure_37 = step_three_figure_37.add(line_16_end_of_exit_impulse.get2D(get_distance_between_two_points(line_16_end_of_exit_impulse.start, line_16_end_of_exit_impulse.anotherPoint)))

        # return step_three_figure_37

        # ============ STEP FOUR =================

        circle_17_r = active_length_entry_pallet_arm
        circle_17_centre = J_start_of_entry_impulse
        towardsS = polar(line_7_entry_start_of_impulse_action.get_angle(), circle_17_r)
        S = (circle_17_centre[0] + towardsS[0], circle_17_centre[1] + towardsS[1])


        circle_18_r = active_length_entry_pallet_arm
        circle_18_centre = K_end_of_entry_impulse
        towardsT = polar(line_15_end_of_entry_impulse.get_angle(), circle_18_r)
        T = (circle_18_centre[0] + towardsT[0], circle_18_centre[1] + towardsT[1])

        circle_19_centre = D_start_of_exit_impulse
        circle_19_r = active_length_exit_pallet_arm
        circle_20_centre = C_end_of_exit_impulse
        circle_20_r = active_length_exit_pallet_arm

        towardsQ = polar(line_8_exit_pallet_start_line_of_action.get_angle() + math.pi, circle_19_r)
        Q = (circle_19_centre[0] + towardsQ[0], circle_19_centre[1] + towardsQ[1])

        towardsR = polar(line_16_end_of_exit_impulse.get_angle() + math.pi, circle_20_r)
        R = (circle_20_centre[0] + towardsR[0], circle_20_centre[1] + towardsR[1])

        step_four_figure_38 = step_three_figure_37
        step_four_figure_38 = step_four_figure_38.add(cq.Workplane("XY").moveTo(circle_17_centre[0], circle_17_centre[1]).circle(circle_17_r))
        step_four_figure_38 = step_four_figure_38.add(cq.Workplane("XY").moveTo(circle_18_centre[0], circle_18_centre[1]).circle(circle_18_r))
        step_four_figure_38 = step_four_figure_38.add(cq.Workplane("XY").moveTo(S[0], S[1]).circle(0.5))
        step_four_figure_38 = step_four_figure_38.add(cq.Workplane("XY").moveTo(T[0], T[1]).circle(0.5))

        step_four_figure_38 = step_four_figure_38.add(cq.Workplane("XY").moveTo(circle_19_centre[0], circle_19_centre[1]).circle(circle_19_r))
        step_four_figure_38 = step_four_figure_38.add(cq.Workplane("XY").moveTo(circle_20_centre[0], circle_20_centre[1]).circle(circle_20_r))
        step_four_figure_38 = step_four_figure_38.add(line_8_exit_pallet_start_line_of_action.get2D(-circle_19_r))
        step_four_figure_38 = step_four_figure_38.add(cq.Workplane("XY").moveTo(Q[0], Q[1]).circle(0.5))
        step_four_figure_38 = step_four_figure_38.add(line_16_end_of_exit_impulse.get2D(-circle_20_r))
        step_four_figure_38 = step_four_figure_38.add(cq.Workplane("XY").moveTo(R[0], R[1]).circle(0.5))

        # return step_four_figure_38

        # ========== STEP FIVE =================

        #entry geometry
        line_23_ST = Line(S, another_point=T)
        line_24_dir = line_23_ST.get_perpendicular_direction(clockwise=False)
        line_24 = Line(average_of_two_points(S, T), direction=line_24_dir)

        line_25_JK = Line(J_start_of_entry_impulse, another_point=K_end_of_entry_impulse)
        line_26_dir = line_25_JK.get_perpendicular_direction(clockwise=False)
        line_26 = Line(average_of_two_points(J_start_of_entry_impulse, K_end_of_entry_impulse), direction=line_26_dir)

        V = line_26.intersection(line_24)

        #exit geometry

        line_27_QR = Line(Q, another_point=R)
        line_28_dir = line_27_QR.get_perpendicular_direction(clockwise=False)
        line_28 = Line(average_of_two_points(Q, R), direction = line_28_dir)

        line_29_DC = Line(D_start_of_exit_impulse, another_point=C_end_of_exit_impulse)
        line_30_dir = line_29_DC.get_perpendicular_direction(clockwise=False)
        line_30 = Line(average_of_two_points(D_start_of_exit_impulse, C_end_of_exit_impulse), direction=line_30_dir)

        W = line_30.intersection(line_28)


        step_five_figure_39 = step_four_figure_38
        step_five_figure_39 = step_five_figure_39.add(line_24.get2D())
        step_five_figure_39 = step_five_figure_39.add(line_26.get2D())
        step_five_figure_39 = step_five_figure_39.add(cq.Workplane("XY").moveTo(V[0], V[1]).circle(0.5))
        step_five_figure_39 = step_five_figure_39.add(line_28.get2D(20))
        step_five_figure_39 = step_five_figure_39.add(line_30.get2D(20))
        step_five_figure_39 = step_five_figure_39.add(cq.Workplane("XY").moveTo(W[0], W[1]).circle(0.5))

        # return step_five_figure_39
        # ============= STEP SIX =============

        line_31_VZ = Line(V, another_point=Z)
        line_32_JKmid_STmid = Line(average_of_two_points(J_start_of_entry_impulse, K_end_of_entry_impulse), another_point=average_of_two_points(S, T))

        PN_centre = line_31_VZ.intersection(line_32_JKmid_STmid)

        line_33_PN = Line(PN_centre, direction=line_31_VZ.get_perpendicular_direction())

        #For an escapement frame arbor axis at Z, point P is the entry pallet arm pivot location at the start of entry impulse and JP is the entry pallet arm active length.
        P = line_33_PN.intersection(line_7_entry_start_of_impulse_action)
        #For an escapement frame arbor axis at Z, point N is the entry pallet arm pivot location at the end of entry impulse and KN is the entry pallet arm active length.
        N = line_33_PN.intersection(line_15_end_of_entry_impulse)



        line_34_ZW = Line(Z, another_point=W)
        line_35_CDmid_QRmid = Line(average_of_two_points(C_end_of_exit_impulse, D_start_of_exit_impulse), another_point=average_of_two_points(Q, R))
        FG_centre = line_35_CDmid_QRmid.intersection(line_34_ZW)
        line_36_FG = Line(FG_centre, direction=line_34_ZW.get_perpendicular_direction())

        #could have been defined earlier, doesn't seem to have been (I think this one was 'obvious' previously)
        line_21_DQ = Line(D_start_of_exit_impulse, another_point=Q)
        line_22_CR = Line(C_end_of_exit_impulse, another_point=R)
        F = line_36_FG.intersection(line_21_DQ)
        G = line_36_FG.intersection(line_22_CR)

        '''
        ■ By virtue of universal properties of W (see APPENDIX), DF will match CG, FW will match GW and (therefore)
        FZ will match GZ, thereby ensuring correct functioning of the exit geometry incorporating Z, D, C, F and G.
        TODO check this has worked!
        '''


        step_six_figure_40 = step_five_figure_39
        step_six_figure_40 = step_six_figure_40.add(line_31_VZ.get2D())
        step_six_figure_40 = step_six_figure_40.add(line_32_JKmid_STmid.get2D())
        step_six_figure_40 = step_six_figure_40.add(line_33_PN.get2D(length=5, both_directions=True))
        step_six_figure_40 = step_six_figure_40.add(cq.Workplane("XY").moveTo(P[0], P[1]).circle(0.5))
        step_six_figure_40 = step_six_figure_40.add(cq.Workplane("XY").moveTo(N[0], N[1]).circle(0.5))
        step_six_figure_40 = step_six_figure_40.add(line_34_ZW.get2D())
        step_six_figure_40 = step_six_figure_40.add(line_35_CDmid_QRmid.get2D())
        step_six_figure_40 = step_six_figure_40.add(line_36_FG.get2D(length=5, both_directions=True))
        step_six_figure_40 = step_six_figure_40.add(cq.Workplane("XY").moveTo(F[0], F[1]).circle(0.5))
        step_six_figure_40 = step_six_figure_40.add(cq.Workplane("XY").moveTo(G[0], G[1]).circle(0.5))
        # return step_six_figure_40


        # ============= STEP SEVEN ==============
        #This line represents the physical connection between the escapement frame arbor axis and the entry pallet arm pivot at the end of entry impulse
        line_37_ZN = Line(Z, another_point=N)
        line_38_ZP = Line(Z, another_point=P)

        #. This is the escaping arc of the entry geometry.
        En = line_38_ZP.get_angle() - line_37_ZN.get_angle()



        line_39_ZF = Line(Z, another_point=F)
        line_40_ZG = Line(Z, another_point=G)

        Ex = line_40_ZG.get_angle() - line_39_ZF.get_angle()



        step_seven_figure_40 = cq.Workplane("XY").circle(radius)
        step_seven_figure_40 = step_seven_figure_40.add(line_3.get2D(radius))
        step_seven_figure_40 = step_seven_figure_40.add(line_4.get2D(radius))
        step_seven_figure_40 = step_seven_figure_40.add(line_5.get2D(radius))
        step_seven_figure_40 = step_seven_figure_40.add(line_6.get2D(radius))
        step_seven_figure_40 = step_seven_figure_40.add(line_10.get2D())
        step_seven_figure_40 = step_seven_figure_40.add(cq.Workplane("XY").moveTo(Z[0], Z[1]).circle(0.5))
        step_seven_figure_40 = step_seven_figure_40.add(cq.Workplane("XY").moveTo(P[0], P[1]).circle(0.5))
        step_seven_figure_40 = step_seven_figure_40.add(cq.Workplane("XY").moveTo(N[0], N[1]).circle(0.5))
        step_seven_figure_40 = step_seven_figure_40.add(cq.Workplane("XY").moveTo(F[0], F[1]).circle(0.5))
        step_seven_figure_40 = step_seven_figure_40.add(cq.Workplane("XY").moveTo(G[0], G[1]).circle(0.5))

        step_seven_figure_40 = step_seven_figure_40.add(line_37_ZN.get2D())
        step_seven_figure_40 = step_seven_figure_40.add(line_38_ZP.get2D())

        step_seven_figure_40 = step_seven_figure_40.add(line_39_ZF.get2D())
        step_seven_figure_40 = step_seven_figure_40.add(line_40_ZG.get2D())


        # return step_seven_figure_40

        # ============= INSTANTANEOUS PALLET NIB LOCKING CORNER LIFTS ====================
        #where the entry composer should keep the pallet arms - this where they come to rest after they "spring" away from the tooth

        #Perfecting the Harrison Twin Pivot Grasshopper Escapement, an older publication from David Heskin, goes into slightly more detail but is slightly different

        #K* is where the entry nib comes to rest: "derived from circular arcs through J centred at Z, through K centred at N"
        circle_around_Z_to_J_r = get_distance_between_two_points(Z, J_start_of_entry_impulse)
        circle_around_N_r = get_distance_between_two_points(K_end_of_entry_impulse, N)

        Kstar_possibilities = get_circle_intersections(Z, circle_around_Z_to_J_r, N, circle_around_N_r)
        #find the one that's nearest to K, not the one that's mirrored on the other size soemwhere
        Kstar_possibility_distances = [get_distance_between_two_points(K_end_of_entry_impulse, Kstar) for Kstar in Kstar_possibilities]
        if Kstar_possibility_distances[0] < Kstar_possibility_distances[1]:
            Kstar = Kstar_possibilities[0]
        else:
            Kstar = Kstar_possibilities[1]

        # C* is where the exit nib comes to rest : "derived from circular arcs ... through Dcentred at Z and through C centred at G"
        circle_around_Z_to_D_r = get_distance_between_two_points(Z, D_start_of_exit_impulse)
        circle_around_G_r = get_distance_between_two_points(G, C_end_of_exit_impulse)
        Cstar_posibilities = get_circle_intersections(Z, circle_around_Z_to_D_r, G, circle_around_G_r)

        Cstar_possibility_distances = [get_distance_between_two_points(C_end_of_exit_impulse, Cstar) for Cstar in Cstar_posibilities]
        if Cstar_possibility_distances[0] < Cstar_possibility_distances[1]:
            Cstar = Cstar_posibilities[0]
        else:
            Cstar = Cstar_posibilities[1]

        diagram_for_points = cq.Workplane("XY")
        diagram_for_points = diagram_for_points.add(cq.Workplane("XY").circle(radius))
        diagram_for_points = diagram_for_points.add(line_6.get2D(length=radius))
        diagram_for_points = diagram_for_points.add(line_5.get2D(length=radius))
        diagram_for_points = diagram_for_points.add(line_3.get2D(length=radius))
        diagram_for_points = diagram_for_points.add(line_4.get2D(length=radius))
        diagram_for_points.add(circleAt(Z, text="Z"))
        diagram_for_points = diagram_for_points.add(line_10.get2D(length=get_distance_between_two_points((0, 0), Z)))
        diagram_for_points.add(circleAt(J_start_of_entry_impulse, text="J"))
        diagram_for_points.add(circleAt(K_end_of_entry_impulse, text="K"))
        diagram_for_points.add(circleAt(Kstar, text="K*"))
        diagram_for_points.add(circleAt(P, text="P"))
        diagram_for_points.add(circleAt(N, text="N"))
        diagram_for_points.add(circleAt(C_end_of_exit_impulse, text="C"))
        diagram_for_points.add(circleAt(D_start_of_exit_impulse, text="D"))
        diagram_for_points.add(circleAt(F, text="F"))
        diagram_for_points.add(circleAt(G, text="G"))
        diagram_for_points.add(circleAt(Cstar, text="C*"))

        self.geometry={}
        #centre of escape wheel, just assumed until now
        self.geometry["O"]=(0,0)
        #entry nib start of impulse
        self.geometry["J"]=J_start_of_entry_impulse
        #entry nib end of impulse. Angle JOK is half a tooth
        self.geometry["K"] = K_end_of_entry_impulse
        #where the nib ends up just after being released. K* (relative to N) is where the exit composer should hold the entry pivot arm
        self.geometry["Kstar"]=Kstar
        #the entry pallet pivot point at start of impulse
        self.geometry["P"]=P
        #the entry pallet pivot point at end of impulse (when the nib swings from K to K*)
        self.geometry["N"]=N
        #The 'anchor' arbour pivot point - fixed to the clock.
        self.geometry["Z"]=Z
        #exit nib start of impulse
        self.geometry["D"]=D_start_of_exit_impulse
        #exit nib end of impulse. Angle DOC is half a tooth
        self.geometry["C"]=C_end_of_exit_impulse
        #where the exit nib ends up just after being released. C* (relative to G) is where the exit composer should hold the exit pivot arm
        self.geometry["Cstar"]=Cstar
        #exit pallet pivot point at start of exit impulse
        self.geometry["F"]=F
        #exit pallet pivot point at end of impulse
        self.geometry["G"]=G

        self.geometry["ax"]=ax


        '''
        The mean torque arm circle is, i think, ultimately dervived from teh choice of diameter, so it needs to be calculated here so we can iterate the diameter to get it right!
        the below copy-pasted and tweaked from the geometry check function
        '''
        geometry = self.geometry
        line_PJ = Line(geometry["P"], another_point=geometry["J"])
        line_DF = Line(geometry["D"], another_point=geometry["F"])
        start_of_impulse_torque_circle_radius_entry = line_PJ.get_shortest_distance_to_point(geometry["Z"])
        start_of_impulse_torque_circle_radius_exit = line_DF.get_shortest_distance_to_point(geometry["Z"])
        line_KN = Line(geometry["K"], another_point=geometry["N"])
        line_GC = Line(geometry["G"], another_point=geometry["C"])
        end_of_impulse_torque_circle_radius_entry = line_KN.get_shortest_distance_to_point(geometry["Z"])
        end_of_impulse_torque_circle_radius_exit = line_GC.get_shortest_distance_to_point(geometry["Z"])
        # check 10b (there are two check 10s): EZ / HZ should match the designer-chosen end/start ratio, T. For Harrison compliant geometries, the ratio should be 3 / 2.
        HZ = start_of_impulse_torque_circle_radius_entry
        EZ = end_of_impulse_torque_circle_radius_entry
        T = EZ / HZ
        # check 12: In the final, scaled geometry, 0.5 (HZ + EZ) = dimension M in Fig. 46 should match the designer-chosen mean torque arm, M*
        M = (EZ + HZ) / 2

        self.geometry["M"] = M





        self.diagrams = [step_one_figure_35, step_two_figure_36, step_three_figure_37, step_four_figure_38, step_five_figure_39, step_six_figure_40, step_seven_figure_40, diagram_for_points]

        return [En, Ex, M]

    def checkGeometry(self, geometry=None, acceptableError=0.00001, loud=False):
        if geometry is None:
            geometry = self.geometry
        #check 1: Angle COD should be the angle subtended by half an escape wheel tooth space
        half_tooth_angle = (math.pi*2/self.teeth)/2
        line_CO = Line(geometry["C"], another_point=geometry["O"])
        line_OD = Line(geometry["O"], another_point=geometry["D"])
        COD = line_CO.get_angle_between_lines(line_OD)
        if loud:
            print("COD: {}deg, half tooth angle:{}deg".format(rad_to_deg(COD), rad_to_deg(half_tooth_angle)))
        if not self.skip_failed_checks:
            assert abs(COD - half_tooth_angle) < acceptableError, "check 1: Angle COD should be the angle subtended by half an escape wheel tooth space"

        #check 2: Angle DOK should be the angle subtended by the minimum tooth spaces spanned.
        minimum_tooth_spaces = floor(self.tooth_span)*math.pi*2/self.teeth
        line_DO = Line(geometry["D"], another_point=geometry["O"])
        line_OK = Line(geometry["O"], another_point=geometry["K"])
        DOK = line_DO.get_angle_between_lines(line_OK)
        if loud:
            print("DOK: {}deg, minimum_tooth_spaces: {}deg".format(rad_to_deg(DOK), rad_to_deg(minimum_tooth_spaces)))
        if not self.skip_failed_checks:
            assert abs(DOK - minimum_tooth_spaces) < acceptableError, "check 2: Angle DOK should be the angle subtended by the minimum tooth spaces spanned."

        #check 3: Angle COJ should be the angle subtended by the maximum tooth spaces spanned.
        maximum_tooth_spaces = math.ceil(self.tooth_span)*math.pi*2/self.teeth
        line_OJ = Line(geometry["O"], another_point=geometry["J"])
        COJ = line_CO.get_angle_between_lines(line_OJ)
        if loud:
            print("COJ: {}deg, maximum_tooth_spaces: {}deg".format(rad_to_deg(COJ), rad_to_deg(maximum_tooth_spaces)))
        if not self.skip_failed_checks:
            assert abs(COJ - maximum_tooth_spaces) < acceptableError, "check 3: Angle COJ should be the angle subtended by the maximum tooth spaces spanned."

        #check 4: Angle JOK should be the angle subtended by half an escape wheel tooth space
        JOK = line_OJ.get_angle_between_lines(line_OK)
        if loud:
            print("JOK: {}deg, half tooth: {}deg".format(rad_to_deg(JOK), rad_to_deg(half_tooth_angle)))
        if not self.skip_failed_checks:
            assert abs(JOK - half_tooth_angle) < acceptableError, "check 4: Angle JOK should be the angle subtended by half an escape wheel tooth space"

        #check 5: JP should equal KN (equal entry pallet arm active lengths at the start and end of impulse).
        JP = get_distance_between_two_points(geometry["J"], geometry["P"])
        KN = get_distance_between_two_points(geometry["K"], geometry["N"])
        if loud:
            print("JP: {}, KN: {}".format(JP, KN))
        if not self.skip_failed_checks:
            assert abs(JP - KN) < acceptableError, "check 5: JP should equal KN (equal entry pallet arm active lengths at the start and end of impulse)."

        #check 6: DF should equal CG (equal exit pallet arm active lengths at the start and end of impulse).
        DF = get_distance_between_two_points(geometry["D"], geometry["F"])
        CG = get_distance_between_two_points(geometry["C"], geometry["G"])
        if loud:
            print("DF: {} CG: {}".format(DF, CG))
        if not self.skip_failed_checks:
            assert abs(DF - CG) < acceptableError, "check 6: DF should equal CG (equal exit pallet arm active lengths at the start and end of impulse)."

        #check 7: PZ should equal NZ (entry pallet pivot to escapement frame axis at the start and end of impulse).
        PZ = get_distance_between_two_points(geometry["P"], geometry["Z"])
        NZ = get_distance_between_two_points(geometry["N"], geometry["Z"])
        if loud:
            print("PZ: {}, NZ: {}".format(PZ, NZ))
        if not self.skip_failed_checks:
            assert abs(PZ - NZ) < acceptableError, "check 7: PZ should equal NZ (entry pallet pivot to escapement frame axis at the start and end of impulse)."

        #check 8: FZ should equal GZ (exit pallet pivot to escapement frame axis at the start and end of impulse).
        FZ = get_distance_between_two_points(geometry["F"], geometry["Z"])
        GZ = get_distance_between_two_points(geometry["G"], geometry["Z"])
        if loud:
            print("FZ: {}, GZ: {}".format(FZ, GZ))
        if not self.skip_failed_checks:
            assert abs(FZ - GZ) < acceptableError, "check 8: FZ should equal GZ (exit pallet pivot to escapement frame axis at the start and end of impulse)."

        #check 9: Angle PJO should match the designer-chosen STEP ONE entry angle (self.an)
        line_PJ = Line(geometry["P"], another_point=geometry["J"])
        PJO = line_PJ.get_angle_between_lines(line_OJ)
        if loud:
            print("PJO: {}deg an: {}deg".format(rad_to_deg(PJO), rad_to_deg(self.an)))
        if not self.skip_failed_checks:
            assert abs(PJO - self.an) < acceptableError, " Angle PJO should match the designer-chosen STEP ONE entry angle (an)"

        '''check 10: Angle HDO should almost match the designer-chosen STEP ONE initial exit angle. Within two
        degrees is proposed, although opinions may differ. A greater deviation from the initial choice suggests
        that an alteration to the mean span should be investigated, as explained on page 41.
        '''
        #I don't ever calculate H, but HDF are in a line, so use line DF instead of HD
        line_DF = Line(geometry["D"], another_point=geometry["F"])
        HDO = line_DF.get_angle_between_lines(line_DO)
        if loud:
            print("HDO/DFO: {}deg ax: {}deg".format(rad_to_deg(HDO), rad_to_deg(geometry["ax"])))
        if not self.skip_failed_checks:
            assert abs(HDO - geometry["ax"]) < deg_to_rad(2), "check 10: Angle HDO should almost match the designer-chosen STEP ONE initial exit angle ax"

        '''
        check 11: Start of impulse lines of action JL and FH should be tangential to the smaller, green, start of impulse
        torque arm circle and end of impulse lines of action KM and GE should be tangential to the larger, red,
        end of impulse torque arm circle.
        
        Again, I've don't calculate L or H (points on the start of impulse torque circle), so I'll try and check that lines JP and FD pass at the right distance from Z
        
        I haven't written a "find the nearest point on the circle from a line" function, so I'll create a circle, find the tangent point that goes through D/P and check the angle between LP and JP is 0
        ...I can't do that as I don't know what the radius is of the torque circle. I'll have to write that function or skip these tests for now
        '''
        start_of_impulse_torque_circle_radius_entry = line_PJ.get_shortest_distance_to_point(geometry["Z"])
        start_of_impulse_torque_circle_radius_exit = line_DF.get_shortest_distance_to_point(geometry["Z"])
        if loud:
            print("Start of impulse torque circle radii: {} {}".format(start_of_impulse_torque_circle_radius_entry, start_of_impulse_torque_circle_radius_exit))

        if not self.skip_failed_checks:
            assert abs(start_of_impulse_torque_circle_radius_entry - start_of_impulse_torque_circle_radius_exit) < acceptableError, "start impulse torque circle radii not equal"

        line_KN = Line(geometry["K"], another_point=geometry["N"])
        line_GC = Line(geometry["G"], another_point=geometry["C"])
        end_of_impulse_torque_circle_radius_entry = line_KN.get_shortest_distance_to_point(geometry["Z"])
        end_of_impulse_torque_circle_radius_exit = line_GC.get_shortest_distance_to_point(geometry["Z"])
        if loud:
            print("End of impulse torque circle radii: {} {}".format(end_of_impulse_torque_circle_radius_entry, end_of_impulse_torque_circle_radius_exit))
        if not self.skip_failed_checks:
            assert abs(end_of_impulse_torque_circle_radius_entry - end_of_impulse_torque_circle_radius_exit) < acceptableError, "End impulse torque circle radii not equal"

        #check 10b (there are two check 10s): EZ / HZ should match the designer-chosen end/start ratio, T. For Harrison compliant geometries, the ratio should be 3 / 2.
        HZ = start_of_impulse_torque_circle_radius_entry
        EZ = end_of_impulse_torque_circle_radius_entry
        T = EZ/HZ
        if loud:
            print("calculated T: {} design T: {}".format(T, self.T))
        if not self.skip_failed_checks:
            assert abs(T - self.T) < acceptableError, " EZ / HZ should match the designer-chosen end/start ratio, T. For Harrison compliant geometries, the ratio should be 3 / 2"

        #check 12: In the final, scaled geometry, 0.5 (HZ + EZ) = dimension M in Fig. 46 should match the designer-chosen mean torque arm, M*
        M = (EZ + HZ)/2
        if loud:
            print("Calculated M: {}, design mean torque arm length: {}".format(M, self.mean_torque_arm_length))
        if not self.skip_failed_checks:
            assert abs(M - self.mean_torque_arm_length) < acceptableError, "In the final, scaled geometry, 0.5 (HZ + EZ) = dimension M in Fig. 46 should match the designer-chosen mean torque arm, M*"

        #check 13: Escaping arcs NZP and FZG should both match the designer-chosen escaping arc, E*, with at least the designer-chosen degree of precision.
        #I think this is a given, because of how I iterate the choice of d/ax to select the escaping arc
        line_NZ = Line(geometry["N"], another_point=geometry["Z"])
        line_ZP = Line(geometry["Z"], another_point=geometry["P"])
        NZP = line_NZ.get_angle_between_lines(line_ZP)

        line_FZ = Line(geometry["F"], another_point=geometry["Z"])
        line_ZG = Line(geometry["Z"], another_point=geometry["G"])
        FZG = line_FZ.get_angle_between_lines(line_ZG)

        if loud:
            print("Escaping angles, NZP: {}deg, FZG:{}deg design:{}deg".format(rad_to_deg(NZP), rad_to_deg(FZG), rad_to_deg(self.escaping_arc)))
        if not self.skip_failed_checks:
            assert abs(FZG - NZP) < acceptableError, "Escaping angles aren't balanced"
            assert abs(FZG - self.escaping_arc) < deg_to_rad(0.1), "Escaping arc isn't close to designed escaping arc. FZG: {}, escaping arc:{}".format(FZG, self.escaping_arc)

    def get_anchor(self):
        #comply with expected interface
        return self.get_frame(leave_in_situ=False)

    def get_frame_pivot_arm_extenders(self):
        '''
        if composer_z_distance_from_frame is larger than a few washers, print little arms to thread on to the screws to keep the composers and thus pallets in the right place on the z axis
        '''

        if self.composer_z_distance_from_frame > 0.8:
            return cq.Workplane("XY").circle(self.frame_wide/2).extrude(self.composer_z_distance_from_frame - WASHER_THICK_M3).cut(self.screws.get_cutter(ignore_head=True, self_tapping=True))

        return None


    def get_frame(self, leave_in_situ=False, thick=-1):
        '''
        Get the anchor-like part (fully 3D) which attaches to the arbour
        rotated and translated so taht (0,0) is in the centre of its arbor
        also rotated so that it lines up with the pendulum being vertical
        HACKY SIDE EFFECTS: sets self.entry_side_end, self.exit_side_end
        (which are used precisely no-where outside this function?)


        '''
        #optionally override the thickness - so we have more options on how to print it, including optionally in two parts
        if thick < 0:
            thick =self.frame_thick
        holeD = self.arbourD
        arm_wide = self.frame_wide
        arbour_circle_r = self.screws.metric_thread * 3.5/2

        #make taller so it's rigid on the arbour? Not sure how to do this iwthout it potentially clashing with pallet arms
        frame = cq.Workplane("XY").tag("base").moveTo(self.geometry["Z"][0], self.geometry["Z"][1]).circle(arm_wide/2).extrude(thick)

        #larger around the arbour - do this instead in ArboursForPlate, where we have a better idea of how the escapement is laid out
        # frame = frame.workplaneFromTagged("base").moveTo(self.geometry["Z"][0], self.geometry["Z"][1]).circle(arbour_circle_r).extrude(self.frame_thick)

        # entry  side
        line_ZP = Line(self.geometry["Z"], another_point=self.geometry["P"])
        dir_ZP_perpendicular = line_ZP.get_perpendicular_direction()

        entry_composer_rest = self.get_composer_rest_screw_centre_pos(self.geometry["J"], self.geometry["P"])
        entry_composer_rest_distance = np.dot(np.subtract(entry_composer_rest, self.geometry["Z"]), line_ZP.dir)


        entry_side_end = np.add(self.geometry["Z"], np.multiply(line_ZP.dir, entry_composer_rest_distance))#self.geometry["P"]#
        #hacky side effect, setting these values to aid with cosmetics
        Z_dir = np.multiply(self.geometry["Z"], 1/np.linalg.norm(self.geometry["Z"]))
        # self.entry_side_end = entry_side_end
        entry_side_end_relative_in_situ = np.subtract(entry_side_end, self.geometry["Z"])
        entry_side_end_relative_x = np.dot(np.cross(Z_dir, (0, 0, 1))[:2], entry_side_end_relative_in_situ)
        entry_side_end_relative_y = np.dot(Z_dir, entry_side_end_relative_in_situ)
        # for lining up cosmetics with the end
        self.entry_side_end_relative = (entry_side_end_relative_x, entry_side_end_relative_y)

        frame = frame.workplaneFromTagged("base").moveTo(self.geometry["Z"][0] + dir_ZP_perpendicular[0] * arm_wide * 0.5, self.geometry["Z"][1] + dir_ZP_perpendicular[1] * arm_wide * 0.5)
        frame = frame.lineTo(entry_side_end[0] + dir_ZP_perpendicular[0] * arm_wide * 0.5, entry_side_end[1] + dir_ZP_perpendicular[1] * arm_wide * 0.5)
        endArc = (entry_side_end[0] - dir_ZP_perpendicular[0] * arm_wide * 0.5, entry_side_end[1] - dir_ZP_perpendicular[1] * arm_wide * 0.5)
        frame = frame.radiusArc(endArc, -arm_wide * 0.50001).lineTo(self.geometry["Z"][0] - dir_ZP_perpendicular[0] * arm_wide * 0.5, self.geometry["Z"][1] - dir_ZP_perpendicular[1] * arm_wide * 0.5)
        frame = frame.close().extrude(thick)

        line_entry_end_to_entry_composer_rest = Line(entry_side_end, another_point=entry_composer_rest)
        holder_r = self.screws.metric_thread*1.5
        arm_to_rest_distance = get_distance_between_two_points(entry_composer_rest, entry_side_end)
        holder_circle_distance = arm_to_rest_distance + (holder_r - self.screws.metric_thread/2)
        holder_circle_centre = np.add(entry_side_end, np.multiply(line_entry_end_to_entry_composer_rest.dir, holder_circle_distance))
        frame = frame.cut(cq.Workplane("XY").moveTo(holder_circle_centre[0], holder_circle_centre[1]).circle(holder_r).extrude(thick))

        # cut hole for entry pallet & composer pivot
        if thick < self.frame_screw_fixing_min_thick:
            frame = frame.union(cq.Workplane("XY").moveTo(self.geometry["P"][0], self.geometry["P"][1]).circle(arm_wide/2).extrude(self.frame_screw_fixing_min_thick).translate((0,0,-self.frame_screw_fixing_min_thick)))
        # frame = frame.faces(">Z").workplane().moveTo(self.geometry["P"][0], self.geometry["P"][1]).circle(self.screws.metric_thread / 2).cutThruAll()
        frame = frame.cut(self.screws.get_cutter(self_tapping=True, ignore_head=True).translate(self.geometry["P"]).translate((0,0,-self.frame_screw_fixing_min_thick)))

        #exit side
        line_ZG = Line(self.geometry["Z"], another_point=self.geometry["G"])
        dir_ZG_perpendicular = line_ZG.get_perpendicular_direction()

        exit_side_end = self.geometry["G"]
        exit_side_end_relative_in_situ = np.subtract(exit_side_end, self.geometry["Z"])
        exit_side_end_relative_x = np.dot(np.cross(Z_dir,(0,0,1))[:2], exit_side_end_relative_in_situ)
        exit_side_end_relative_y = np.dot(Z_dir, exit_side_end_relative_in_situ)
        #for lining up cosmetics with the end
        self.exit_side_end_relative = (exit_side_end_relative_x, exit_side_end_relative_y)
        frame = frame.workplaneFromTagged("base").moveTo(self.geometry["Z"][0] + dir_ZG_perpendicular[0]*arm_wide*0.5, self.geometry["Z"][1] + dir_ZG_perpendicular[1]*arm_wide*0.5)
        frame = frame.lineTo(self.geometry["G"][0] + dir_ZG_perpendicular[0]*arm_wide*0.5, self.geometry["G"][1] + dir_ZG_perpendicular[1]*arm_wide*0.5)
        endArc = (self.geometry["G"][0] - dir_ZG_perpendicular[0]*arm_wide*0.5, self.geometry["G"][1] - dir_ZG_perpendicular[1]*arm_wide*0.5)
        frame = frame.radiusArc(endArc, -arm_wide*0.50001).lineTo(self.geometry["Z"][0] - dir_ZG_perpendicular[0]*arm_wide*0.5, self.geometry["Z"][1] - dir_ZG_perpendicular[1]*arm_wide*0.5)
        frame = frame.close().extrude(thick)

        #exit composer rest
        exit_composer_rest = self.get_composer_rest_screw_centre_pos(self.geometry["Cstar"], self.geometry["G"])
        #negatives here because line ZG goes in the opposite way. we could let them cancel out, but this is clearer in terms of what we want to happen
        exit_composer_rest_along_arm = -np.dot(np.subtract(exit_composer_rest, self.geometry["G"]), line_ZG.dir)
        exit_composer_rest_base = np.add(self.geometry["G"], np.multiply(line_ZG.dir, -exit_composer_rest_along_arm))

        exit_composer_rest_line = Line(exit_composer_rest_base, another_point=exit_composer_rest)
        exit_composer_rest_base_left = np.add(exit_composer_rest_base, np.multiply(line_ZG.dir, -arm_wide/2))
        exit_composer_rest_base_right = np.add(exit_composer_rest_base, np.multiply(line_ZG.dir, arm_wide / 2))
        exit_composer_rest_top_left = np.add(exit_composer_rest, np.multiply(line_ZG.dir, -arm_wide / 2))
        exit_composer_rest_top_right = np.add(exit_composer_rest, np.multiply(line_ZG.dir, arm_wide / 2))
        # exit_composer

        #radiusArc(npToSet(exit_composer_rest_top_right), arm_wide/2)
        #lineTo(exit_composer_rest_top_right[0], exit_composer_rest_top_right[1])
        frame = frame.workplaneFromTagged("base").moveTo(exit_composer_rest_base_left[0], exit_composer_rest_base_left[1]).lineTo(exit_composer_rest_top_left[0], exit_composer_rest_top_left[1]).\
            sagittaArc(np_to_set(exit_composer_rest_top_right), -self.screws.metric_thread / 2).lineTo(exit_composer_rest_base_right[0], exit_composer_rest_base_right[1]).close().extrude(thick)

        # cut hole for exit pallet pivot
        if thick < self.frame_screw_fixing_min_thick:
            #make it chunkier first
            frame = frame.union(cq.Workplane("XY").moveTo(self.geometry["G"][0], self.geometry["G"][1]).circle(arm_wide/2).extrude(self.frame_screw_fixing_min_thick).translate((0,0,-self.frame_screw_fixing_min_thick)))
        # frame = frame.faces(">Z").workplane().moveTo(self.geometry["G"][0], self.geometry["G"][1]).circle(self.screws.metric_thread / 2).cutThruAll()
        frame = frame.cut(self.screws.get_cutter(self_tapping=True, ignore_head=True).translate(self.geometry["G"]).translate((0,0,-self.frame_screw_fixing_min_thick)))
            # frame = frame.add(star)



        #cut hole for arbour
        frame = frame.cut(cq.Workplane("XY").moveTo(self.geometry["Z"][0], self.geometry["Z"][1]).circle(holeD/2).extrude(thick*2))

        if not leave_in_situ:
            #rotate and translate so it's upright with 0,0 where the arbour should be
            frame = self.rotateToUpright(frame).translate((0,-np.linalg.norm(self.geometry["Z"]),0))

            #rotate so it's aligned with a vertical pendulum
            frame = frame.rotate((0, 0, 0), (0, 0, 1), rad_to_deg(-self.escaping_arc / 2))
            #
            # if self.xmas:
            #     #this is a massive bodge doing it here, if I'm giong to make a habit of themed clocks I should create a more generic way of customising parts
            #     star_thick=3
            #     star_size = 75
            #     star = get_star(star_thick=star_thick, star_size=star_size)
            #     start_inset_thick = LAYER_THICK*2
            #     star_inset = get_star(star_thick=start_inset_thick, star_size=star_size*0.7)
            #
            #
            #     # star = self.rotateToUpright(star.translate(self.geometry["Z"]))
            #     #arbour_circle_r isn't actually used anymore, so go for 10mm, which is the size of the inner d of the bearing used, so the tip of the bottom of the star lines up with the bottom of the
            #     #circle around the arbour
            #     star = star.translate((0, star_size/2 - 10/2, self.frame_thick - star_thick))
            #     star_inset = star_inset.translate((0, star_size/2 - 10/2, self.frame_thick - start_inset_thick))
            #     #the geometry is in the position of the start of entry pallet engaging, rotate so it's in the centre of the escaping arc
            #     # star = star.rotate((0, 0, 0), (0, 0, 1), radToDeg(self.escaping_arc / 2))
            #     #.translate(self.geometry["Z"])
            #     frame = frame.add(star)
            #
            #     frame = frame.cut(star_inset)
            #     #bodgily save this
            #     self.star_inset=star_inset
            #
            #     # recut hole for arbour
            #     frame = frame.cut(cq.Workplane("XY").circle(holeD / 2).extrude(self.frame_thick * 2))



        return frame

    def rotateToUpright(self, part, in_situ=True):
        '''
        take a part made from the geometry and realign so the frame arbour is at the top

        if in-situ assume 0,0 is centre of the escaep wheel
        '''
        # rotate so that Z is at the top
        line_OZ = Line(self.geometry["O"], another_point=self.geometry["Z"])
        part = part.rotate((0, 0, 0), (0, 0, 1), rad_to_deg((math.pi / 2 - line_OZ.get_angle())))

        return part

    def get_pallet_arm_bend_start(self, nib_pos, pivot_pos):
        '''
        Get the position of where the arm bends. Assume arm is a straight line of width self.pallet_arm_wide from pivot_pos to
        arm_bend_start (returned)
        '''
        # angle between line of arm and the nib
        nib_offset_angle = self.nib_offset_angle

        line_pivot_to_nib = Line(pivot_pos, another_point=nib_pos)
        distance_to_nib = get_distance_between_two_points(nib_pos, pivot_pos)
        # distance from pivot that the bend towards the nib starts
        distance_nib_bend_start = distance_to_nib * 0.8


        # angle that is along the tangent of the wheel
        nib_tangent_angle = line_pivot_to_nib.get_angle()
        arm_angle = line_pivot_to_nib.get_angle() - nib_offset_angle

        line_along_arm = Line(pivot_pos, angle=arm_angle)

        arm_bend_start = np.add(pivot_pos, np.multiply(line_along_arm.dir, distance_nib_bend_start))
        return arm_bend_start

    def get_composer_rest_screw_centre_pos(self, nib_pos, pivot_pos):
        '''
        In the top left corner of the composer is a screw to add weight. this screw will extend out the back of the composer so it will come into contact with the frame arm
        This gets the position of the centre of that screw when the composer should be resting on that arm

        the screw centre is :
        (-composer_length, self.composer_height)
        '''
        pallet_arm_bend_start = self.get_pallet_arm_bend_start(nib_pos=nib_pos, pivot_pos=pivot_pos)

        line_along_arm = Line(pivot_pos, another_point=pallet_arm_bend_start)

        composer_length = get_distance_between_two_points(pivot_pos, pallet_arm_bend_start)

        arm_angle = line_along_arm.get_angle()

        rest_pos_base = np.add(pivot_pos, np.multiply(line_along_arm.dir, composer_length))
        rest_screw_pos = np.add(rest_pos_base, polar(arm_angle - math.pi/2, self.composer_height))

        return rest_screw_pos

    def get_composer(self, nib_pos, pivot_pos, for_printing=True, extra_length_fudge=0):
        '''
        like pallet arm, assumes wheel rotates clockwise and both arms have their nibs 'left' of the pivot point
        '''


        pallet_arm_bend_start = self.get_pallet_arm_bend_start(nib_pos=nib_pos, pivot_pos=pivot_pos)
        line_along_arm = Line(pivot_pos, another_point=pallet_arm_bend_start)

        #make a shape which has the pivot_pos at (0,0) and assumes pallet arm is horizontal facing left, then rotate and translate into position
        composer_length = get_distance_between_two_points(pivot_pos, pallet_arm_bend_start)

        screw_position =  (-composer_length, self.composer_height)
        around_screw_r = self.screws.metric_thread / 2 + self.composer_thick
        top_left_corner = (screw_position[0] - around_screw_r, screw_position[1] + around_screw_r)


        #bottom chunky arm which attaches to the pivot
        composer_arm = cq.Workplane("XY").tag("base").moveTo(-self.composer_arm_wide/2,0).radiusArc((self.composer_arm_wide/2, 0), -self.composer_arm_wide/2)\
            .line(0, top_left_corner[1]).line(-self.composer_arm_wide,0).close().extrude(self.composer_thick)

        #top arm
        composer = composer_arm.union(composer_arm.translate((0,0,self.pallet_thick + self.composer_thick + self.composer_pivot_space)))

        #rest of composer
        composer_total_thick = self.pallet_thick + self.composer_thick*2 + self.composer_pivot_space
        #arm along the top
        composer = composer.workplaneFromTagged("base").moveTo(self.composer_arm_wide/2, top_left_corner[1]).lineTo(screw_position[0], screw_position[1] + around_screw_r).\
            line(0, - self.composer_thick).lineTo(self.composer_arm_wide/2, top_left_corner[1] - self.composer_thick).close().extrude(composer_total_thick)
        #arm that holds the pallet in place
        composer = composer.workplaneFromTagged("base").moveTo(screw_position[0] - self.composer_thick/2, screw_position[1]).lineTo(screw_position[0] - self.composer_thick/2, self.pallet_arm_wide/2 - extra_length_fudge).\
            line(self.composer_thick, 0).lineTo(screw_position[0] + self.composer_thick/2, screw_position[1]).close().extrude(composer_total_thick)

        #hole to rotate around pivot
        #experimental - try removing + self.loose_on_pivot/2 and using a 3mm drill. Not sure how well this will work given the holes are printed within the layer lines
        composer = composer.cut(cq.Workplane("XY").circle(self.screws.metric_thread/2 ).extrude(1000))
        #hole to hold screw for weight
        composer = composer.union(cq.Workplane("XY").moveTo(screw_position[0], screw_position[1]).circle(around_screw_r).extrude(self.composer_thick*2 + self.pallet_thick + self.composer_pivot_space))
        # composer = composer.cut(cq.Workplane("XY").moveTo(screw_position[0], screw_position[1]).circle(self.screws.metric_thread/2).extrude(1000))
        composer = composer.cut(self.screws.get_cutter(ignore_head=True, self_tapping=True).rotate((0,0,0),(0,0,1),360/6).translate(screw_position))

        if not for_printing:
            #rotate and translate into place
            composer = composer.rotate((0,0,0), (0,0,1), rad_to_deg(line_along_arm.get_angle()) - 180)
            composer = composer.translate(pivot_pos)
        else:
            #put flat on its back
            composer = composer.rotate((0,0,0),(1,0,0),-90)

        return composer

    # def get_composer2(self, nib_pos, pivot_pos, for_printing=True, extra_length_fudge=0):
    #     '''
    #     Can I make one that's a bit less of a rectangle?
    #     '''

    def get_pallet_arm(self, nib_pos, pivot_pos, for_printing=False, exit=False):
        '''
        Assumes wheel rotates clockwise and both arms have their nibs left of the pivot point
        exit - if True reduce the size of the "tooth" at the bottom of the arm as it will clash with the escape wheel
        if false, extend size and angle of the bottom tooth

        Originally both arms were basically the same, but now adjusting the shapes of the teeth significantly from each other

        '''
        arm = cq.Workplane("XY").tag("base").moveTo(pivot_pos[0], pivot_pos[1]).circle(self.screws.metric_thread).extrude(self.pallet_thick)

        line_pivot_to_nib = Line(pivot_pos, another_point=nib_pos)
        line_nib_to_escape_wheel = Line(nib_pos, another_point=self.geometry["O"])
        distance_to_nib = get_distance_between_two_points(nib_pos, pivot_pos)
        #I want this to be longer so the counterweight works better, but any larger than this and the entry arm will clash with any extra rod that stick through the frame
        distance_to_counterweight = distance_to_nib * 0.4

        # #angle that is along the tangent of the wheel
        nib_tangent_angle = line_pivot_to_nib.get_angle()
        nib_to_escape_wheel_angle = line_nib_to_escape_wheel.get_angle()

        # 0.6 works when there's no wonkyness in the frame and wheel
        #0.8 looks awfully close on the preview, but I think when printed should be much better
        #basically want these to be as big as possible to help make up for wonkyness from having the escapement out the front
        nib_end_r = self.pallet_arm_wide*0.75#0.6
        nib_base_end_r = nib_end_r
        if exit:
            #make the nib slightly smaller so it doesn't hit the previous tooth on the way past
            #0.7 still sliiightly grazes the previous tooth sometimes, but smaller was having problems with skipping teeth - sometimes the exit pallet would lift away by itself
            #may or may not have been a specific printing problem, but not sure how many attempts to want to make, so leaving this at 0.7
            #0.65 didn't graze the previous tooth. Revisit this in the future.
            #back to 0.65 for clock 53 with escape wheel and anchor both held at either end, so they should be the correct distance from each other
            nib_base_end_r = self.pallet_arm_wide*0.6#5


        arm_bend_start = self.get_pallet_arm_bend_start(nib_pos=nib_pos, pivot_pos=pivot_pos)

        nib_bend_r = (distance_to_nib - get_distance_between_two_points(pivot_pos, arm_bend_start))

        line_along_arm = Line(pivot_pos, another_point=arm_bend_start)
        arm_angle = line_along_arm.get_angle()

        nib_base = np.add(nib_pos, polar(nib_tangent_angle + math.pi / 2, nib_base_end_r))
        nib_top = np.add(nib_pos, polar(nib_tangent_angle - math.pi / 6, nib_end_r))

        bend_end_r = self.pallet_arm_wide/2
        if exit:
            bend_end_r*=0.75

        nib_before_base = np.add(nib_pos, polar(arm_angle - math.pi, bend_end_r))

        bottom_of_pivot = np.add(pivot_pos, polar(arm_angle + math.pi/2, self.pallet_arm_wide/2))
        top_of_pivot = np.add(pivot_pos, polar(arm_angle - math.pi / 2, self.pallet_arm_wide/2))

        #from pivot to the nib
        arm = arm.workplaneFromTagged("base").moveTo(bottom_of_pivot[0], bottom_of_pivot[1])



        bottom_of_bend_start = np.add(arm_bend_start, polar(arm_angle + math.pi/2, self.pallet_arm_wide/2))
        top_of_bend_start = np.add(arm_bend_start, polar(arm_angle - math.pi / 2, self.pallet_arm_wide/2))

        arm = arm.lineTo(bottom_of_bend_start[0], bottom_of_bend_start[1])
        arm = arm.radiusArc((nib_before_base[0], nib_before_base[1]), -( nib_bend_r - self.pallet_arm_wide/2 ))
        if exit:
            arm = arm.lineTo(nib_base[0], nib_base[1])
        else:
            arm = arm.tangentArcPoint((nib_base[0], nib_base[1]), relative=False)
        arm = arm.lineTo(nib_pos[0], nib_pos[1])
        arm = arm.lineTo(nib_top[0], nib_top[1])

        arm = arm.radiusArc((top_of_bend_start[0], top_of_bend_start[1]), nib_bend_r + nib_end_r)
        arm = arm.lineTo(top_of_pivot[0], top_of_pivot[1])

        arm = arm.close().extrude(self.pallet_thick)

        #from pivot to the counterweight
        counteweight_pos = np_to_set(np.add(pivot_pos, np.multiply(line_along_arm.dir, -distance_to_counterweight)))
        bottom_of_counterweight = np.add(counteweight_pos, polar(arm_angle + math.pi/2, self.pallet_arm_wide/2))
        top_of_counterweight = np.add(counteweight_pos, polar(arm_angle - math.pi / 2, self.pallet_arm_wide/2))
        arm = arm.workplaneFromTagged("base").moveTo(bottom_of_pivot[0], bottom_of_pivot[1]).lineTo(bottom_of_counterweight[0], bottom_of_counterweight[1])
        arm = arm.lineTo(top_of_counterweight[0], top_of_counterweight[1]).lineTo(top_of_pivot[0], top_of_pivot[1])
        arm = arm.close().extrude(self.pallet_thick)

        #counterweight screw hole holder
        arm = arm.moveTo(counteweight_pos[0], counteweight_pos[1]).circle(self.screws.metric_thread).extrude(self.pallet_thick)


        #
        # # pallet_angle = line_pivot_to_nib.getAngle() - nib_angle
        #

        #
        #
        # #if the pallet arm continued into a straight line, this would be perpendicularily above the nib
        # virtual_corner = polar(line_pivot_to_nib.getAngle() - nib_angle, distance_to_nib)
        #
        # bend_r = distanceBetweenTwoPoints(virtual_corner, nib_pos)
        #
        # distance_bend_start_from_pivot = math.cos(nib_angle) * distance_to_nib - bend_r
        #
        # line_pivot_to_virtual_corner = Line(pivot_pos, anotherPoint=virtual_corner)
        #
        # bend_start = (pivot_pos[0] + line_pivot_to_virtual_corner.dir[0]*distance_bend_start_from_pivot, pivot_pos[1] + line_pivot_to_virtual_corner.dir[1]*distance_bend_start_from_pivot)

        # line_along_arm = Line(pivot_pos, angle=pallet_angle)
        #
        # start_of_bend = (pivot_pos[0] + line_along_arm.dir[0]*bend_start_from_pivot, pivot_pos[1] + line_along_arm.dir[1]*bend_start_from_pivot)
        #
        # start_of_bend_to_nib = Line(start_of_bend, anotherPoint=nib_pos)


        # hole for arm to pivot aroudn is NOT loose - drill it out with a 3mm drill bit for a much less wobbly and lower friction fit
        arm = arm.cut(cq.Workplane("XY").moveTo(pivot_pos[0], pivot_pos[1]).circle(self.screws.metric_thread / 2).extrude(self.pallet_thick))
        # arm = arm.cut(cq.Workplane("XY").moveTo(counteweight_pos[0], counteweight_pos[1]).circle(self.screws.metric_thread / 2).extrude(self.pallet_thick))
        arm = arm.cut(self.screws.get_cutter(self_tapping=True, ignore_head=True).translate(counteweight_pos))

        return arm

    def getExitPalletArm(self, for_printing=True):
        return self.get_pallet_arm(self.geometry["Cstar"], self.geometry["G"], for_printing=for_printing, exit=True)

    def getExitComposer(self, for_printing=True):
        return self.get_composer(self.geometry["Cstar"], self.geometry["G"], for_printing=for_printing, extra_length_fudge=self.exit_composer_extra_fudge)

    def getEntryPalletArm(self, for_printing=True):
        return self.get_pallet_arm(self.geometry["J"], self.geometry["P"], for_printing=for_printing)

    def getEntryComposer(self, for_printing=True):
        return self.get_composer(self.geometry["J"], self.geometry["P"], for_printing=for_printing, extra_length_fudge=self.entry_composer_extra_fudge)


    def get_wheel_thick(self):
        return self.wheel_thick

    def get_anchor_thick(self):
        '''
        Just the thickness of the bit which is on the arbor (in case I ever put the grasshopper between the plates)
        '''
        return self.frame_thick# + self.composer_z_distance_from_frame + self.composer_thick + self.pallet_thick + self.composer_thick + self.composer_pivot_space

    def get_wheel_inner_r(self):

        return self.radius - self.tooth_height

    def get_wheel_2d(self):
        # was 1.2, anchor's wheel tip is 1, but I think with a 0.3mm nozzle we can do better
        # we really want it as thin as possible to make the pallet ends as big as possible
        # tooth_tip_width=1.2
        tooth_tip_width = 0.7

        #angles from O
        #tooth_base_angle=(math.pi*2/self.teeth)*0.3
        tooth_base_angle =  get_angle_of_chord(self.diameter/2-self.tooth_height, tooth_tip_width)
        tooth_tip_angle=(math.pi*2/self.teeth)/2

        tooth_tip_width_angle = get_angle_of_chord(self.diameter/2, tooth_tip_width)#tooth_tip_width/self.diameter
        inner_r = self.get_wheel_inner_r()
        # tooth_height = self.radius - inner_r
        tooth_angle = math.pi * 2 / self.teeth

        wheel = cq.Workplane("XY")

        start = polar(0, inner_r)
        wheel = wheel.moveTo(start[0], start[1])


        for tooth in range(self.teeth):
            angle = -tooth*tooth_angle

            start = polar(angle, inner_r)
            tip_start = polar(angle - tooth_tip_angle + tooth_tip_width_angle/2, self.radius)
            tip_end = polar(angle - tooth_tip_angle - tooth_tip_width_angle/2, self.radius)
            base = polar(angle - tooth_base_angle, inner_r)
            end = polar(angle - tooth_angle, inner_r)

            wheel = wheel.lineTo(tip_start[0], tip_start[1])
            wheel = wheel.radiusArc(tip_end, -self.radius)
            wheel = wheel.lineTo(base[0], base[1])
            wheel = wheel.radiusArc(end, -inner_r)

        wheel = wheel.close()

        return wheel

    def get_wheel(self, style=GearStyle.SOLID):
        #I think this is just for models, so fudge the inner radius
        return Gear.cut_style(self.get_wheel_2d().extrude(self.wheel_thick), self.get_wheel_inner_r(), inner_radius=10, style=style)

    def rotate_anchor_to_centre_swing(self, anchor_part):
        # centre = (0, 0)
        # if not centre_on_anchor:
        # return anchor_part
        centre = self.geometry["Z"]
        anchor_part = anchor_part.rotate((centre[0], centre[1], 0), (centre[0], centre[1], 1), rad_to_deg(-self.escaping_arc / 2))
        return anchor_part
    def get_parts_in_situ(self, style=GearStyle.HONEYCOMB, leave_out_wheel_and_frame=False, centre_on_anchor=False):
        #all parts in situ for pendulum vertical

        # grasshopper = cq.Workplane("XY")
        parts = {}
        composer_z = self.frame_thick + self.composer_z_distance_from_frame
        pallet_arm_z = composer_z + self.composer_thick + self.composer_pivot_space / 2

        

        if not leave_out_wheel_and_frame:
            parts["escape_wheel"]=self.get_wheel(style=style).translate((0, 0, pallet_arm_z + (self.pallet_thick - self.wheel_thick) / 2))
            parts["anchor"]=self.rotateToUpright(self.rotate_anchor_to_centre_swing(self.get_frame(leave_in_situ=True)))

        pivot_extenders = self.get_frame_pivot_arm_extenders()
        if pivot_extenders is not None:
            parts["pivot_extender_0"]=self.rotateToUpright(self.rotate_anchor_to_centre_swing(pivot_extenders.translate((self.geometry["G"][0], self.geometry["G"][1], self.frame_thick))))
            parts["pivot_extender_1"]=self.rotateToUpright(self.rotate_anchor_to_centre_swing(pivot_extenders.translate((self.geometry["P"][0], self.geometry["P"][1], self.frame_thick))))

        parts["exit_pallet_arm"]=self.rotateToUpright(self.rotate_anchor_to_centre_swing((self.getExitPalletArm(for_printing=False)).translate((0, 0, pallet_arm_z))))
        parts["entry_pallet_arm"]=self.rotateToUpright(self.rotate_anchor_to_centre_swing((self.getEntryPalletArm(for_printing=False)).translate((0, 0, pallet_arm_z))))
        parts["entry_composer"]=self.rotateToUpright(self.rotate_anchor_to_centre_swing((self.getEntryComposer(for_printing=False)).translate((0, 0, composer_z))))
        parts["exit_composer"]=self.rotateToUpright(self.rotate_anchor_to_centre_swing((self.getExitComposer(for_printing=False)).translate((0, 0, composer_z))))

        if centre_on_anchor:
            for part in parts:
                parts[part] = parts[part].translate((0, -np.linalg.norm(self.geometry["Z"]), 0))


        return parts


    def get_assembled(self, style=GearStyle.HONEYCOMB, leave_out_wheel_and_frame=False, centre_on_anchor=False):

        parts = self.get_parts_in_situ(style = style, leave_out_wheel_and_frame=leave_out_wheel_and_frame, centre_on_anchor=centre_on_anchor)

        grasshopper = cq.Workplane("XY")
        for part in parts:
            grasshopper.add(parts[part])

        return grasshopper

        # grasshopper = cq.Workplane("XY")
        # composer_z = self.frame_thick + self.composer_z_distance_from_frame
        # pallet_arm_z = composer_z + self.composer_thick + self.composer_pivot_space / 2
        #
        # def rotate_anchor(anchor_part):
        #     # centre = (0, 0)
        #     # if not centre_on_anchor:
        #     # return anchor_part
        #     centre = self.geometry["Z"]
        #     anchor_part = anchor_part.rotate((centre[0], centre[1], 0), (centre[0], centre[1], 1), rad_to_deg(-self.escaping_arc / 2))
        #     return anchor_part
        #
        # if not leave_out_wheel_and_frame:
        #     grasshopper = grasshopper.add(self.get_wheel(style=style).translate((0, 0, pallet_arm_z + (self.pallet_thick - self.wheel_thick) / 2)))
        #     grasshopper = grasshopper.add(self.rotateToUpright(rotate_anchor(self.getFrame(leave_in_situ=True))))
        #
        # pivot_extenders = self.getFramePivotArmExtenders()
        # if pivot_extenders is not None:
        #     grasshopper = grasshopper.add(self.rotateToUpright(rotate_anchor(pivot_extenders.translate((self.geometry["G"][0], self.geometry["G"][1], self.frame_thick)))))
        #     grasshopper = grasshopper.add(self.rotateToUpright(rotate_anchor(pivot_extenders.translate((self.geometry["P"][0], self.geometry["P"][1], self.frame_thick)))))
        #
        # grasshopper = grasshopper.add(self.rotateToUpright(rotate_anchor((self.getExitPalletArm(for_printing=False)).translate((0, 0, pallet_arm_z)))))
        # grasshopper = grasshopper.add(self.rotateToUpright(rotate_anchor((self.getEntryPalletArm(for_printing=False)).translate((0, 0, pallet_arm_z)))))
        # grasshopper = grasshopper.add(self.rotateToUpright(rotate_anchor((self.getEntryComposer(for_printing=False)).translate((0, 0, composer_z)))))
        # grasshopper = grasshopper.add(self.rotateToUpright(rotate_anchor((self.getExitComposer(for_printing=False)).translate((0, 0, composer_z)))))
        #
        # if centre_on_anchor:
        #     grasshopper = grasshopper.translate((0,-np.linalg.norm(self.geometry["Z"]),0))
        #
        #
        # return grasshopper

    def getComposerZThick(self):
        return self.pallet_thick + self.composer_pivot_space + self.composer_thick*2

    def get_wheel_base_to_anchor_base_z(self):
        '''
        REturn Z change between the bottom of the wheel and the bottom of the anchor
        '''
        return -(self.getComposerZThick()/2 + self.composer_z_distance_from_frame + self.frame_thick - self.wheel_thick/2)

    def output_STLs(self, name="clock", path="../out"):
        out = os.path.join(path, "{}_grasshopper_wheel.stl".format(name))
        print("Outputting ", out)
        exporters.export(self.get_wheel(), out)

        out = os.path.join(path, "{}_grasshopper_frame.stl".format(name))
        print("Outputting ", out)
        exporters.export(self.get_frame(), out)

        out = os.path.join(path, "{}_grasshopper_entry_pallet_arm.stl".format(name))
        print("Outputting ", out)
        exporters.export(self.getEntryPalletArm(), out)

        out = os.path.join(path, "{}_grasshopper_exit_pallet_arm.stl".format(name))
        print("Outputting ", out)
        exporters.export(self.getExitPalletArm(), out)

        out = os.path.join(path, "{}_grasshopper_entry_composer.stl".format(name))
        print("Outputting ", out)
        exporters.export(self.getEntryComposer(), out)

        out = os.path.join(path, "{}_grasshopper_exit_composer.stl".format(name))
        print("Outputting ", out)
        exporters.export(self.getExitComposer(), out)

        pivot_extenders = self.get_frame_pivot_arm_extenders()
        if pivot_extenders is not None:
            out = os.path.join(path, "{}_grasshopper_pivot_extender.stl".format(name))
            print("Outputting ", out)
            exporters.export(pivot_extenders, out)

class GrashopperEscapementTidierComposers(GrasshopperEscapement):


    def generate_geometry(self, **kwargs):
        super().generate_geometry(**kwargs)

        ''' then calculate everything for the arms and composers here so we don't have that logic distributed across
        the various different get_* functions
        The general idea is that the pivot point and nib point for each pallet is the only "fixed" information
        we can choose where to place the frame arms, the composer shapes, the composer rests, everything
        
        so we can scrap functions like "get_composer_rest_screw_centre_pos"
        '''

        #the pallet arm bend starts from the original design seem worth keeping

        self.frame_pivot = self.geometry["Z"]

        self.exit_pivot_pos =  self.geometry["G"]
        self.exit_nib_pos = self.geometry["Cstar"]
        self.exit_arm_bend_start = self.get_pallet_arm_bend_start(nib_pos=self.exit_nib_pos, pivot_pos=self.exit_pivot_pos)

        self.entry_pivot_pos =self.geometry["P"]
        self.entry_nib_pos = self.geometry["J"]
        self.entry_arm_bend_start = self.get_pallet_arm_bend_start(nib_pos=self.entry_nib_pos, pivot_pos=self.entry_pivot_pos)

        # pivot point for exit pallet
        self.frame_exit_side_end = self.exit_pivot_pos

        line_ZP = Line(self.frame_pivot, another_point=self.entry_pivot_pos)
        # entry_composer_rest = self.get_composer_rest_screw_centre_pos(self.geometry["J"], self.geometry["P"])
        # entry_composer_rest_distance = np.dot(np.subtract(entry_composer_rest, self.geometry["Z"]), line_ZP.dir)
        entry_arm_straight_length = get_distance_between_two_points(self.entry_pivot_pos, self.entry_arm_bend_start)
        entry_arm_pivot_distance = get_distance_between_two_points(self.frame_pivot, self.entry_pivot_pos)

        frame_entry_side_length = entry_arm_straight_length + entry_arm_pivot_distance + 1
        #entry side is long enough that the composer could rest on top of it
        self.frame_entry_side_end = np_to_set(np.add(self.frame_pivot, np.multiply(line_ZP.dir, frame_entry_side_length)))

        #new decision: I will just specify where the composer_frame_rest_pos is and where the composer_arm_rest_pos is, then the composer can figure out how to build
        #an arm which does that
        #plan: I still like the idea of semi circular arms, so make the rest on that radius
        #for printing upside down in one peice actually the old design was better.
        # any other way will requireprinting on the side in two peices or with supports
        frame_entry_arm_line = Line(self.frame_pivot, another_point=self.frame_entry_side_end)
        frame_entry_arm_perpendicular_dir = frame_entry_arm_line.get_perpendicular_direction(clockwise=True)
        self.frame_entry_arm_top_line = Line(np_to_set(np.add(self.frame_pivot, np.multiply(frame_entry_arm_perpendicular_dir, self.frame_wide / 2))), direction=frame_entry_arm_line.dir)
        self.entry_composer_frame_rest_pos = self.frame_entry_arm_top_line.intersection_with_circle(self.entry_pivot_pos, entry_arm_straight_length, line_length=frame_entry_side_length)[0]



    # def get_composer_rest_screw_centre_pos(self, nib_pos, pivot_pos):
    #     '''
    #     In the top left corner of the composer is a screw to add weight. this screw will extend out the back of the composer so it will come into contact with the frame arm
    #     This gets the position of the centre of that screw when the composer should be resting on that arm
    #
    #     the screw centre is :
    #     (-composer_length, self.composer_height)
    #     '''
    #     pallet_arm_bend_start = self.getPalletArmBendStart(nib_pos=nib_pos, pivot_pos=pivot_pos)
    #
    #     line_along_arm = Line(pivot_pos, another_point=pallet_arm_bend_start)
    #
    #     composer_length = get_distance_between_two_points(pivot_pos, pallet_arm_bend_start)
    #
    #     arm_angle = line_along_arm.get_angle()
    #
    #     rest_pos_base = np.add(pivot_pos, np.multiply(line_along_arm.dir, composer_length))
    #     rest_screw_pos = np.add(rest_pos_base, polar(arm_angle - math.pi/2, self.composer_height))
    #
    #     return rest_screw_pos

class Pendulum:
    '''
    NOTE - this used to be responsible for generating the anchor and crutch
    Responsibility for the anchor and suspension are now part of ArborForPlate (and SuspensionSpringPendulumBits, FrictionFitPendulumBits or entirely internal to ArborForPlate)

    now it generates the pendulum bob and the hand avoider ring (although this is often now used as a pillar avoider)
    '''
    def __init__(self, threaded_rod_m=3, hand_avoider_inner_d=-1, bob_d=100, bob_thick=15, hand_avoider_height=-1, bob_text=None,
                 detail_thick=LAYER_THICK, font=None, bob_nut_d=-1, support_hollow=True, bob_nut_thick=-1):
        #if this is teh default (-1), then the hand avoider is round, if this is provided then it's a round ended rectangle
        self.hand_avoider_height=hand_avoider_height
        if self.hand_avoider_height < 0:
            self.hand_avoider_height = hand_avoider_inner_d

        self.hand_avoider_thick = get_nut_containing_diameter(threaded_rod_m) + 2
        self.threaded_rod_m=threaded_rod_m

        # was 0.5, which is plenty of space, but can slowly rotate. 0.1 seems to be a tight fit that help stop it rotate over time
        self.rod_hole_r = self.threaded_rod_m/2 + 0.1

        self.hand_avoider_inner_d=hand_avoider_inner_d

        self.style = BobStyle.SIMPLE

        self.support_hollow = support_hollow

        # self.knife_edge_angle = knife_edge_angle

        self.hand_avoider_wide = 5

        self.tolerance = 0.1

        self.rod_screws = MachineScrew(threaded_rod_m)
        self.lid_screws = MachineScrew(threaded_rod_m)

        self.bob_nut_d = bob_nut_d
        if self.bob_nut_d < 0:
            self.bob_nut_d = bob_d * 0.3
        if self.bob_nut_d > 25:
            self.bob_nut_d = 25
        self.bob_nut_thick= bob_nut_thick
        if self.bob_nut_thick < 0:
            self.bob_nut_thick = bob_thick * 2 / 3
        self.bob_r= bob_d / 2
        self.bob_thick = bob_thick

        #list of strings that can optionally be appled to the front of the bob
        self.bob_text = bob_text
        self.detail_thick = detail_thick
        #font is array of fonts to support multiple different fonts (for one very specific use case!)
        self.font = font
        if self.font is None:
            self.font = [DEFAULT_FONT]

        self.text_thick = LAYER_THICK*2

        #hole for the bob nut
        self.gap_height = self.bob_nut_thick + 0.5
        self.gap_width = self.bob_nut_d + 1

        # space to put stuff for extra weight! Will try some steel shot soon
        self.wall_thick = 2.5
        self.slot_thick = self.wall_thick / 2

        #pretty well centred, but might make it hard to fit larger stuff inside!
        #self.bobLidNutPositions=[(self.gapWidth/3, self.bobR*0.55), (-self.gapWidth/3, self.bobR*0.55)]

        self.bob_lid_nut_positions = [(self.gap_width / 3, self.bob_r * 0.75), (-self.gap_width / 3, self.bob_r * 0.75)]
        #TODO use this properly, just for BOM at the moment
        self.bob_lid_screws = MachineScrew(self.threaded_rod_m, countersunk=False)


    def get_BOM(self):

        instructions = f"""![Bob example](./bob.jpg \"Bob example\")

Check that the pendulum rod can freely move through the centre of the bob, and if it can't use a {self.threaded_rod_m}mm drill bit to clean up the hole.
        
The pendulum bob needs to be relatively heavy so I use steel shot to fill the hollow bob. Anything relatively cheap and dense should work fine so long as it can be poured inside easily. I use a funnel to help.
        
Once the bob is full, screw the lid onto the back with the two fixing screws.
        
Insert the nyloc nut into the bottom of the bob nut. If you insert it threaded side first it will be easier to screw the nut onto the threaded rod later.

Slot the nut into the hole in the centre of the bob and insert the pendulum rod through the top of the bob and thread the nut onto the rod.

At the top of the threaded pendulum rod first thread a nyloc nut, then thread the half nut. Use two spanners (or pliers) to lock these two nuts together. These nuts need to be very firmly locked together so they won't rotate when you adjust the rate of the pendulum with the 3D printed nut in the centre of the bob.

![Pendulum top example](./pendulum_top.jpg \"Pendulum top example\")
"""

        bom = BillOfMaterials("Pendulum Bob", assembly_instructions=instructions)
        bom.add_image("bob.jpg")
        bom.add_image("pendulum_top.jpg")
        bom.add_model(self.get_bob_assembled())
        if self.support_hollow:
            lid_screws_length = get_nearest_machine_screw_length(self.bob_thick - self.wall_thick, self.bob_lid_screws)
            bom.add_item(BillOfMaterials.Item(f"{self.bob_lid_screws} {lid_screws_length:.0f}mm", quantity=2, purpose="Bob lid fixing screws"))
            bom.add_item(BillOfMaterials.Item("Steel shot", purpose="Add weight to pendulum"))
        bom.add_item(BillOfMaterials.Item(f"M{self.threaded_rod_m} nyloc nut", purpose="Bob nut friction"))
        bom.add_item(BillOfMaterials.Item(f"M{self.threaded_rod_m} nyloc nut", purpose="Top of pendulum rod"))
        bom.add_item(BillOfMaterials.Item(f"M{self.threaded_rod_m} half nut", purpose="Top of pendulum rod"))

        #note that the pendulum rod itself is added later by the Assembly, which knows its length

        if self.hand_avoider_inner_d > 0:
            #there is a ring in the pendulum, need some nuts!
            bom.add_item(BillOfMaterials.Item(f"M{self.threaded_rod_m} nyloc nut", quantity=2, purpose="Insert into top and bottom of ring"))
            bom.add_item(BillOfMaterials.Item(f"M{self.threaded_rod_m} half nut", quantity=2, purpose="Screw onto thread and lock against ring to stop ring twisting"))

        #note this does not know the length of the pendulum, nor the lengths of different bits of rods if there is a ring in the pendulum
        #so that will be done in Assembly
        bom.add_printed_parts(self.get_printed_parts())
        return bom

    def get_bob_assembled(self, hollow=True):
        '''
        properly centred on 0,0,0 so it can be translated into place for a model
        '''
        if not self.support_hollow:
            hollow = False

        bob = self.get_bob(hollow=hollow).rotate((0, 0, self.bob_thick / 2), (0, 1, self.bob_thick / 2), 180).translate((0,0,-self.bob_thick/2))

        bob = bob.add(self.get_bob_nut().translate((0, 0, -self.bob_nut_thick / 2)).rotate((0, 0, 0), (1, 0, 0), 90))

        if hollow:
            bob = bob.add(self.get_bob_lid().translate((0,0,-self.bob_thick/2)))

        return bob

    def hand_avoider_is_circle(self):
        return self.hand_avoider_height == self.hand_avoider_inner_d

    def get_hand_avoider(self):
        '''
        Get a circular part which attaches inline with pendulum rod, so it can go over the hands (for a front-pendulum)
        '''

        if self.hand_avoider_inner_d < 0:
            return None

        extra_r=self.hand_avoider_wide
        if self.hand_avoider_is_circle():
            avoider = cq.Workplane("XY").circle(self.hand_avoider_inner_d / 2).circle(self.hand_avoider_inner_d / 2 + extra_r).extrude(self.hand_avoider_thick)
        else:
            avoider = cq.Workplane("XY").moveTo(-self.hand_avoider_inner_d / 2 - extra_r, 0).line(0, self.hand_avoider_height / 2 - self.hand_avoider_inner_d / 2).\
                radiusArc((self.hand_avoider_inner_d / 2 + extra_r, self.hand_avoider_height / 2 - self.hand_avoider_inner_d / 2), self.hand_avoider_inner_d / 2 + extra_r).line(0, -self.hand_avoider_height / 2 + self.hand_avoider_inner_d / 2).mirrorX().extrude(self.hand_avoider_thick)

            avoider = avoider.cut(cq.Workplane("XY").moveTo(-self.hand_avoider_inner_d / 2, 0).line(0, self.hand_avoider_height / 2 - self.hand_avoider_inner_d / 2). \
                                  radiusArc((self.hand_avoider_inner_d / 2 , self.hand_avoider_height / 2 - self.hand_avoider_inner_d / 2), self.hand_avoider_inner_d / 2).line(0, -self.hand_avoider_height / 2 + self.hand_avoider_inner_d / 2).mirrorX().extrude(self.hand_avoider_thick))



        nut_d = self.rod_screws.get_nut_containing_diameter(wiggle=0)#get_nut_containing_diameter(self.threaded_rod_m)
        #this wasn't originally intended to use nyloc, but slotting nyloc into a whole for a normal nut works well
        nut_thick = self.rod_screws.get_nut_height()#METRIC_NUT_DEPTH_MULT * self.threaded_rod_m



        nut_space = cq.Workplane("XZ").moveTo(0, self.hand_avoider_thick / 2).polygon(6, nut_d).extrude(nut_thick).translate((0, -self.hand_avoider_height / 2 + 0.5, 0))
        avoider = avoider.cut(nut_space)

        nut_space2 = cq.Workplane("XZ").moveTo(0, self.hand_avoider_thick / 2).polygon(6, nut_d).extrude(nut_thick).translate((0, self.hand_avoider_height / 2 + nut_thick - 0.5, 0))
        avoider = avoider.cut(nut_space2)

        # avoider = avoider.faces(">Y").workplane().moveTo(0,self.handAvoiderThick/2).circle(self.threadedRodM/2).cutThruAll()
        avoider = avoider.cut(cq.Workplane("XZ").circle(self.threaded_rod_m / 2).extrude(self.hand_avoider_height * 4).translate((0, self.hand_avoider_height, self.hand_avoider_thick / 2)))
        return avoider



    def get_bob_text(self):
        '''
        returns None if there is no text on this bob
        this text is face-down, ready in position for the rest of the bob (which is printed front face down)
        '''

        if self.bob_text is None:
            return None

        text_height = self.bob_r * 0.6
        text_width = self.bob_r * 1.2
        text_spaces = [TextSpace(0, self.gap_height * 3 / 4 + text_height / 2, width=text_width, height=text_height, text=self.bob_text[0], font=self.font[0], thick=self.text_thick)]
        if len(self.bob_text) > 1:
            text_spaces.append(TextSpace(0, -(self.gap_height * 3 / 4 + text_height / 2), width=text_width, height=text_height, text=self.bob_text[1], font=self.font[1 % len(self.font)], thick=self.text_thick))

        max_text_size = min([text_space.get_text_max_size() for text_space in text_spaces])

        for space in text_spaces:
            space.set_size(max_text_size)

        text = cq.Workplane("XY")

        for text_space in text_spaces:
            text = text.add(text_space.get_text_shape())

        return text

    def get_nut_hole_cutter(self):
        return cq.Workplane("XY").rect(self.gap_width, self.gap_height).extrude(self.bob_thick * 2)

    def get_rod_and_nut_cutter(self):
        # rectangle for the nut, with space for the threaded rod up and down
        cut = self.get_nut_hole_cutter().faces(">Y").workplane().moveTo(0, self.bob_thick / 2).circle(self.rod_hole_r).extrude(self.bob_r * 2). \
            faces("<Y").workplane().moveTo(0, self.bob_thick / 2).circle(self.rod_hole_r).extrude(self.bob_r * 2)

        return cut

    def hollow_out_bob(self, bob):
        # hexagon shell around the rod so shot won't escape
        rod_case = cq.Workplane("XY").polygon(6, diameter=self.threaded_rod_m * 2).extrude(self.bob_r * 4).rotate((0, 0, 0), (1, 0, 0), 90).translate((0, self.bob_r * 2, self.bob_thick / 2))
        rod_case = rod_case.intersect(bob)
        # return bob
        bob = bob.shell(-self.wall_thick)
        return bob


        # encase the rod hole so we can fill with shot without a rod
        bob = bob.union(rod_case)

        return bob

    def get_bob(self, hollow=True):



        circle = cq.Workplane("XY").circle(self.bob_r)

        #nice rounded edge
        bob = cq.Workplane("XZ").lineTo(self.bob_r, 0).radiusArc((self.bob_r, self.bob_thick), -self.bob_thick * 0.9).lineTo(0, self.bob_thick).close().sweep(circle)

        #was 0.5, which is plenty of space, but can slowly rotate. 0.1 seems to be a tight fit that help stop it rotate over time
        extraR=0.1



        #rectangle for the nut, with space for the threaded rod up and down
        cut = cq.Workplane("XY").rect(self.gap_width, self.gap_height).extrude(self.bob_thick * 2).faces(">Y").workplane().moveTo(0, self.bob_thick / 2).circle(self.threaded_rod_m / 2 + extraR).extrude(self.bob_r * 2).\
            faces("<Y").workplane().moveTo(0, self.bob_thick / 2).circle(self.threaded_rod_m / 2 + extraR).extrude(self.bob_r * 2)
        bob=bob.cut(cut)


        if hollow:
            # could make hollow with shell, but that might be hard to print, so doing it manually
            # bob = bob.shell(-2)
            weightHole = cq.Workplane("XY").circle(self.bob_r - self.wall_thick).extrude(self.bob_thick - self.wall_thick * 2).translate((0, 0, self.wall_thick))

            notHole = cut.shell(self.wall_thick)
            #don't have a floating tube through the middle, give it something below
            notHole = notHole.union(cq.Workplane("XY").rect(self.threaded_rod_m + extraR * 2 + self.wall_thick * 2, self.bob_r * 2).extrude(self.bob_thick / 2 - self.wall_thick).translate((0, 0, self.wall_thick)))

            for pos in self.bob_lid_nut_positions:
                notHole = notHole.union(cq.Workplane("XY").moveTo(pos[0], pos[1]).circle(self.threaded_rod_m * 1.5).extrude(self.bob_thick - self.wall_thick))

            weightHole = weightHole.cut(notHole)

            lid = self.get_bob_lid(True)

            weightHole = weightHole.union(lid.translate((0, 0, self.bob_thick - self.wall_thick)))

            bob = bob.cut(weightHole)

            for pos in self.bob_lid_nut_positions:
                bob = bob.cut(self.lid_screws.get_cutter(self_tapping=True, ignore_head=True, head_space_length=0).translate((pos[0],pos[1],self.wall_thick)))


        #add a little S <--> F text
        textSize = self.gap_height
        bob = bob.union(cq.Workplane("XY").moveTo(0, 0).text("S", textSize, LAYER_THICK*2, combine="cut", halign='center', valign='center', kind="bold").translate((-self.gap_width / 2 - textSize * 0.75, 0, self.bob_thick)))
        bob = bob.union(cq.Workplane("XY").moveTo(0, 0).text("F", textSize, LAYER_THICK * 2, combine="cut", halign='center', valign='center', kind="bold").translate((self.gap_width / 2 + textSize * 0.75, 0, self.bob_thick)))

        text = self.get_bob_text()

        if text is not None:
            bob = bob.cut(text)

        return bob

    def get_bob_lid(self, for_cutting=False, for_printing=True):
        '''
        extraslot size for the slot, but not for the lid itself

        it looks like I went to a lot of effort to calculate the arc across the top and I can't really follow my old logic anymore.
        '''

        wall_thick = self.wall_thick
        slot_thick = self.slot_thick

        if not for_cutting:
            #reduce size a tiny bit so it can fit into the slot
            slot_thick-=0.2
            wall_thick+=0.2

        # add space for a lid
        # don't want the whole of the back open, just some
        angle = math.acos((self.gap_width / 2) / (self.bob_r - wall_thick))
        angle2 = math.acos((self.gap_width / 2 + slot_thick) / (self.bob_r - wall_thick + slot_thick))
        #I think I can get rid of the "inside" bit - it wasn't calculated right so doesn't fit well anyway
        if for_cutting:
            lid = cq.Workplane("XY").moveTo(self.gap_width / 2, self.gap_height / 2 + wall_thick).lineTo(self.gap_width / 2, math.sin(angle) * (self.bob_r - wall_thick)). \
                radiusArc((-self.gap_width / 2, math.sin(angle) * (self.bob_r - wall_thick)), -(self.bob_r - wall_thick)).lineTo(-self.gap_width / 2, self.gap_height / 2 + wall_thick).close().extrude(wall_thick - slot_thick)
            lid = lid.faces(">Z").workplane()
        else:
            lid = cq.Workplane("XY")
        lid = lid.moveTo(self.gap_width / 2 + slot_thick, self.gap_height / 2 + wall_thick - slot_thick).lineTo(math.cos(angle2) * (self.bob_r - wall_thick + slot_thick),
                                                                                                                                     math.sin(angle2) * (self.bob_r - wall_thick + slot_thick)). \
            radiusArc((-math.cos(angle2) * (self.bob_r - wall_thick + slot_thick), math.sin(angle2) * (self.bob_r - wall_thick + slot_thick)), -(self.bob_r - wall_thick + slot_thick)).lineTo(-self.gap_width / 2 - slot_thick,
                                                                                                                                                                                         self.gap_height / 2 + wall_thick - slot_thick).close().extrude(
            wall_thick - slot_thick)
        if not for_cutting:
            for pos in self.bob_lid_nut_positions:
                lid =  lid.faces(">Z").workplane().moveTo(pos[0], pos[1]).circle(self.threaded_rod_m / 2).cutThruAll()

        return lid

    def get_bob_nut(self, for_printing=True):
        '''
        note - replaceable now by HandTurnableNut
        '''
        #TODO consider calculating how much time+- a single segment might be
        segments = 20
        knobble_r = self.bob_nut_d / 30
        r= self.bob_nut_d / 2 - knobble_r

        knobbleAngle = knobble_r*2/r
        # nonSegmentAngle=math.pi*2/segments - segmentAngle

        nut = cq.Workplane("XY").moveTo(r,0)

        dA = math.pi*2 / segments

        for i in range(segments):
            angle = dA * i
            start = polar(angle, r)
            nobbleStart = polar(angle + dA - knobbleAngle, r)
            nobbleEnd = polar(angle + dA, r)
            nut = nut.radiusArc(nobbleStart,-r)
            nut = nut.radiusArc(nobbleEnd, -knobble_r)
        nut = nut.close().extrude(self.bob_nut_thick).faces(">Z").workplane().circle(self.threaded_rod_m / 2 + 0.25).cutThruAll()

        # currently assuming M3
        nutD=get_nut_containing_diameter(3, 0.1)
        #and going to try a nyloc nut to see if that stops it untightening itself
        nutHeight=get_nut_height(3, nyloc=True)

        nutSpace=cq.Workplane("XY").polygon(6,nutD).extrude(nutHeight).translate((0, 0, self.bob_nut_thick - nutHeight))

        chamfer = knobble_r

        chamfered_nut = cq.Workplane("XY").circle(self.bob_nut_d/2).extrude(self.bob_nut_thick).edges(">Z").chamfer(chamfer).edges("<Z").chamfer(chamfer)
        # return chamfered_nut
        nut = nut.intersect(chamfered_nut)
        # chamfer = 0.4
        # nut = nut.edges(">Z").chamfer(chamfer).edges("<Z").chamfer(chamfer)

        nut = nut.cut(nutSpace)
        return nut

    def get_printed_parts(self):
        parts = [
            BillOfMaterials.PrintedPart("bob_solid", self.get_bob(hollow=False), purpose="Solid pendulum bob alternative", tolerance=self.tolerance),
        ]

        if self.support_hollow:
            parts += [
                BillOfMaterials.PrintedPart("bob_hollow", self.get_bob(), purpose="Hollow pendulum bob for filling with something heavy", tolerance=self.tolerance),
                BillOfMaterials.PrintedPart("bob_nut", self.get_bob_nut(), purpose="Nut to adjust rate of clock"),
                BillOfMaterials.PrintedPart("bob_lid", self.get_bob_lid(), purpose="Lid for back of hollow bob to keep heavy filling inside"),
            ]

        if self.hand_avoider_inner_d > 0:
            parts.append(BillOfMaterials.PrintedPart("ring", self.get_hand_avoider(), purpose="Ring for pendulum to slot over hands or plate pillar"))

        return parts

    def output_STLs(self, name="clock", path="../out"):
        if self.hand_avoider_inner_d > 0:
            out = os.path.join(path, "{}_pendulum_hand_avoider.stl".format(name))
            print("Outputting ", out)
            exporters.export(self.get_hand_avoider(), out)

        out = os.path.join(path, "{}_bob.stl".format(name))
        print("Outputting ", out)
        exporters.export(self.get_bob(), out)

        if self.bob_text is not None:
            out = os.path.join(path, "{}_bob_text.stl".format(name))
            print("Outputting ", out)
            exporters.export(self.get_bob_text(), out)

        out = os.path.join(path, "{}_bob_solid.stl".format(name))
        print("Outputting ", out)
        exporters.export(self.get_bob(hollow=False), out)

        out = os.path.join(path, "{}_bob_nut.stl".format(name))
        print("Outputting ", out)
        exporters.export(self.get_bob_nut(), out)

        out = os.path.join(path, "{}_bob_lid.stl".format(name))
        print("Outputting ", out)
        exporters.export(self.get_bob_lid(), out)

class FancyPendulum(Pendulum):
    '''

    Trying an idea: filling with shot after the nut and rod are in place, so I don't have to put plastic around the hole through the centre.
    the shot is too big to get through the gaps and shouldn't foul up the nut

    '''
    def __init__(self, bob_d=50, bob_thick=20, lid_fixing_screws = None):
        bob_nut_thick=bob_thick*0.25

        min_thick = MachineScrew(3).get_nut_height(nyloc=True)+1
        if bob_nut_thick < min_thick:
            bob_nut_thick = min_thick

        super().__init__(bob_d=bob_d, bob_thick=bob_thick, bob_nut_d=bob_d * 0.4, support_hollow=True, bob_nut_thick=bob_nut_thick)
        self.tolerance = 0.02
        self.wall_thick = 2
        self.fillet_r = self.bob_thick * 0.1
        self.side_chamfer = self.bob_thick / 2 - self.fillet_r  / 2
        if self.bob_r < 25:
            #shell was failing, quick workaround
            self.front_chamfer = self.bob_r*0.3
        else:
            self.front_chamfer = self.side_chamfer * 0.75
        self.cone_start_r = self.bob_r * 0.45
        self.centre_r = ((self.bob_r - self.front_chamfer) + self.cone_start_r)/2
        angle_span = deg_to_rad(50)
        angles = [math.pi / 2 - angle_span / 2, math.pi / 2 + angle_span / 2]
        self.lid_fixing_positions = [polar(angle, self.centre_r) for angle in angles]

        self.lid_wide = (self.bob_r - self.front_chamfer - self.cone_start_r) - self.wall_thick/2#*0.75
        if self.lid_wide < 4.5:
            #bit of a bodge, but otherwise really can't fit a funnel or shot in!
            self.lid_wide = 4.5

        self.bob_lid_screws = lid_fixing_screws
        if self.bob_lid_screws is None:
            self.bob_lid_screws = MachineScrew(2, countersunk=True)
            # length = get_nearest_machine_screw_length(self.bob_thick / 2, self.bob_lid_screws)
            length = get_nearest_machine_screw_length(self.wall_thick + 8, self.bob_lid_screws)
            self.bob_lid_screws.length = length

    def get_bob_lid(self, for_cutting=False, for_printing=True):

        lid_wide = self.lid_wide

        thick = self.wall_thick
        if for_cutting:
            lid_wide += 0.1



        lid = get_stroke_arc(self.lid_fixing_positions[0], self.lid_fixing_positions[1], self.centre_r, wide=lid_wide, thick=thick)
        # lid = get_stroke_line(self.lid_fixing_positions, wide=lid_wide, thick=thick)

        if not for_cutting:
            for pos in self.lid_fixing_positions:
                lid = lid.cut(self.bob_lid_screws.get_cutter().translate(pos))

        if for_printing:
            lid = lid.rotate((0,0,0), (0,1,0),180).translate((0,0, thick))

        return lid

    def get_bob(self, hollow=True, for_printing=True):
        bob = cq.Workplane("XY").circle(self.bob_r).extrude(self.bob_thick)


        #just round the centre edges, not either face
        bob = bob.edges().chamfer(self.side_chamfer, self.front_chamfer).edges("(not>Z) and (not<Z)").fillet(self.fillet_r)

        cone = cq.Solid.makeCone(radius2=self.gap_height/2, radius1=self.cone_start_r, height=self.bob_thick*0.3)

        bob = bob.cut(cone).cut(cone.rotate((0,0,0), (1,0,0),180).translate((0,0, self.bob_thick)))

        bob = bob.cut(self.get_nut_hole_cutter())

        if hollow:

            bob = self.hollow_out_bob(bob)
            bob = bob.cut(self.get_bob_lid(for_cutting=True))

            for pos in self.lid_fixing_positions:
                pillar_r = self.bob_lid_screws.metric_thread/2 + 1.5
                pillar_top_r = self.lid_wide/2 + 1
                pillar_top_height = pillar_top_r - pillar_r
                bob = bob.union(cq.Workplane("XY").circle(pillar_r).extrude(self.bob_thick-self.wall_thick).translate(pos).translate((0,0,self.wall_thick)))
                #tops of pillars so that the top surface (printed as overhang) has something to rest on. could do this a few ways, but this is lazy and easy
                pillar_top = cq.Workplane("XY").add(cq.Solid.makeCone(radius1=pillar_top_r, radius2=pillar_r, height=pillar_top_height)).translate(pos).translate((0,0, self.wall_thick))

                #chop out the uneeded bits
                line_to_screw = Line((0,0), another_point=pos)
                top_outer = np_to_set(np.multiply(line_to_screw.dir, self.bob_r))
                top = (0, self.bob_r)
                pillar_top_cutter = cq.Workplane("XY").lineTo(top_outer[0], top_outer[1]).lineTo(top[0], top[1]).close().extrude(pillar_top_height).translate((0,0,self.wall_thick))

                pillar_top = pillar_top.cut(pillar_top_cutter)
                bob = bob.union(pillar_top)
                bob = bob.cut(self.bob_lid_screws.get_cutter(self_tapping=True).translate(pos))

        bob = bob.cut(self.get_rod_and_nut_cutter())
        text_width = self.bob_r - self.front_chamfer - self.cone_start_r
        text_x = self.centre_r
        text_height = text_width
        bob = bob.union(cq.Workplane("XY").moveTo(0, 0).text("S", text_height, LAYER_THICK * 2, combine="cut", halign='center', valign='center', kind="bold").rotate((0,0,0),(0,1,0), 180).translate((text_x, 0, 0)))
        bob = bob.union(cq.Workplane("XY").moveTo(0, 0).text("F", text_height, LAYER_THICK * 2, combine="cut", halign='center', valign='center', kind="bold").rotate((0,0,0),(0,1,0), 180).translate((-text_x, 0, 0)))

        if for_printing:
            bob = bob.rotate((0,0,0), (0,1,0),180).translate((0,0,self.bob_thick))

        return bob

    def get_bob_assembled(self, hollow=True):
        '''
        base class built bob upside down and rotated, FancyPendulum builds it in the right orentation
        properly centred on 0,0,0 so it can be translated into place for a model
        '''
        if not self.support_hollow:
            hollow = False

        bob = self.get_bob(hollow=hollow, for_printing=False).translate((0,0,-self.bob_thick/2))

        bob = bob.add(self.get_bob_nut(for_printing=False).translate((0, 0, -self.bob_nut_thick / 2)).rotate((0, 0, 0), (1, 0, 0), 90))

        if hollow:
            bob = bob.add(self.get_bob_lid(for_printing=False).translate((0,0,-self.bob_thick/2)))

        return bob

def animateEscapement(escapement, frames=100, path="out", name="escapement_animation", overswing_deg=2, period=1.5):
    '''
    There is osmethign wrong here, it works for a 40 or 48 tooth escapment, but not for a 30 tooth
    '''
    svgOpt = {"showAxes": False,
                    "projectionDir": (0, 0, 1),
                    "width": 1280,
                    "height": 720,
                    }
    #in GIF terms (100ths of a second, I think)
    timePerFrame = int(round((period * 100) / frames))

    #can't find a better way to stop the camera moving about, than giving it something at the edges that doesn't change
    boundingBox = cq.Workplane("XY").rect(escapement.diameter * 1.25, escapement.diameter * 1.75)

    toothAngle_deg = 360 / escapement.teeth

    palletAngleFromWheel_deg = (toothAngle_deg / 2 - escapement.drop_deg)

    wheelAngle_toothAtEndOfExitPallet_deg = rad_to_deg(math.pi / 2 + escapement.anchor_angle / 2) - palletAngleFromWheel_deg / 2
    #increment (-ve for clockwise) by drop
    wheelAngle_toothAtStartOfEntryPallet_deg = wheelAngle_toothAtEndOfExitPallet_deg - escapement.drop_deg#(toothAngle_deg - escapement.drop_deg)
    wheelAngle_toothAtEndOfEntryPallet_deg = wheelAngle_toothAtStartOfEntryPallet_deg - palletAngleFromWheel_deg
    wheelAngle_toothAtStartOfExitPallet_deg = wheelAngle_toothAtEndOfEntryPallet_deg - escapement.drop_deg#(toothAngle_deg - escapement.drop_deg)

    # wheel_angle_deg = wheelAngle_toothAtEndOfExitPallet_deg  # -3.8  -4.1  -2 #- radToDeg(escapement.toothAngle - escapement.drop)/2#-3.3 - drop - 3.5 -
    anchorAngle_startOfExitPallet_deg = escapement.lock_deg / 2 -escapement.lift_deg / 2
    anchorAngle_endOfExitPallet_deg =  escapement.lock_deg / 2 + escapement.lift_deg / 2
    anchorAngle_startOfEntryPallet_deg = -escapement.lock_deg / 2 + escapement.lift_deg / 2
    anchorAngle_endOfEntryPallet_deg = -escapement.lock_deg / 2 - escapement.lift_deg / 2


    #pendulum swings by simple harmonic motion, a sine wave, so the entire animations spans 2pi
    circlePerFrame = math.pi*2/frames

    swingAmplitude_rad = (escapement.lift + escapement.lock + deg_to_rad(overswing_deg)) / 2

    #when not free running, this is the pallet/lock face we're against, when free running it's where we'll be in contact with NEXT
    toothContactWithEntry=False
    wheelFreeRunning=False
    #not free running and also not against locking face
    toothOnPallet=True
    #angle per frame, when free running
    wheelSpeed = -4*toothAngle_deg/frames
    # wheelStartAngle_deg = wheelAngle_toothAtEndOfExitPallet_deg
    wheel_angle_deg = wheelAngle_toothAtEndOfExitPallet_deg

    # anchor_angle_rad_lastPos = degToRad(anchorAngle_toothAtEndOfExitPallet_deg)

    def getAnchorAngleForFrame_rad(frame):
        return math.sin(circlePerFrame * frame + math.asin(deg_to_rad(anchorAngle_endOfExitPallet_deg) / swingAmplitude_rad)) * swingAmplitude_rad

    for frame in range(frames):

        print("frame", frame)

        #starting at the point where a tooth is leaving the exit pallet, when frame == 0 anchor angle == anchorAngle_toothAtEndOfExitPallet_deg
        anchor_angle_rad = getAnchorAngleForFrame_rad(frame)

        print("anchor_angle", rad_to_deg(anchor_angle_rad))
        print("anchorAngle_toothAtEndOfExitPallet_deg", anchorAngle_endOfExitPallet_deg)

        anchor_angle = rad_to_deg(anchor_angle_rad)
        #bodge
        if frame > 0:
            if wheelFreeRunning:
                print("wheel running free")
                if toothContactWithEntry:
                    print("heading towards entry")
                    if (wheel_angle_deg + wheelSpeed) < wheelAngle_toothAtStartOfEntryPallet_deg:
                        wheel_angle_deg =  wheelAngle_toothAtStartOfEntryPallet_deg
                        wheelFreeRunning = False
                        # exit locking face
                        toothContactWithEntry = True
                        toothOnPallet = False
                        print("locked against entry")
                else:
                    print("heading towards exit")
                    # remembering that clockwise is -ve
                    if wheel_angle_deg + wheelSpeed < wheelAngle_toothAtStartOfExitPallet_deg:
                        # this will come into contact with the locking edge of the entry pallet
                        wheel_angle_deg = wheelAngle_toothAtStartOfExitPallet_deg
                        wheelFreeRunning = False
                        toothContactWithEntry = False
                        toothOnPallet = False
                        print("locked against exit")

                #if we're still free-running, rotate
                if wheelFreeRunning:
                    #carry on rotating
                    wheel_angle_deg+= wheelSpeed
                    print("wheel still running free")

            else:
                #wheel is not free running, it is either in lock or in contact with a pallet
                print("wheel not running free")
                if toothOnPallet:
                    print("tooth on pallet")
                    #actually on the pallet
                    # rotate the wheel at teh same rate as the anchor (bodge?)

                    # wheel_angle_deg += -abs(radToDeg(getAnchorAngleForFrame_rad(frame) - getAnchorAngleForFrame_rad(frame -1)))

                    wheel_angle_deg += -abs(rad_to_deg(getAnchorAngleForFrame_rad(frame + 1) - getAnchorAngleForFrame_rad(frame)))

                    if not toothContactWithEntry and anchor_angle > anchorAngle_endOfExitPallet_deg:
                        #tooth has left exit pallet
                        wheelFreeRunning = True
                        toothOnPallet = False
                        toothContactWithEntry=True
                        print("left exit pallet")
                    elif toothContactWithEntry and anchor_angle < anchorAngle_endOfEntryPallet_deg:
                        # tooth has left entry pallet
                        wheelFreeRunning = True
                        toothOnPallet = False
                        toothContactWithEntry = False
                        print("left entry pallet")
                else:
                    print("wheel is locked")
                    #against a locking face
                    if toothContactWithEntry and anchor_angle < anchorAngle_startOfEntryPallet_deg:
                        #now against the entry pallet
                        toothOnPallet = True
                        print("now in contact with entry pallet")

                    elif not toothContactWithEntry and anchor_angle > anchorAngle_startOfExitPallet_deg:
                        toothOnPallet = True
                        print("now in contact with exit pallet")




        #TODO, check if anchor angle is where the wheel should be locked, heading to being locked, or moving along one of the pallets
        #then choose a speed to move when the wheel is moving freely and work out how to match up the speed with the pallets
        #should be able to figure out how many frames are required across the lift angle with arcsine somehow?

        # #
        wholeObject = escapement.get_anchor_2d().rotate((0, escapement.anchor_centre_distance, 0), (0, escapement.anchor_centre_distance, 1), anchor_angle).add(escapement.get_wheel_2d().rotateAboutCenter((0, 0, 1), wheel_angle_deg))

        wholeObject = wholeObject.add(boundingBox)

        exporters.export(wholeObject, os.path.join(path,"{}_{:02d}.svg".format(name, frame)), opt=svgOpt)

        # show_object(wholeObject.add(cq.Workplane("XY").circle(escapement.diameter/2)))
        # return
        # print("frame",frame)

        # # # svgString = exporters.getSVG(exporters.toCompound(wholeObject), opts=svgOpt)
        # # # print(svgString)

    os.system("{} -delay {}, -loop 0 {}/{}_*.svg {}/{}.gif".format(IMAGEMAGICK_CONVERT_PATH, timePerFrame,  path, name,path, name))

class HandTurnableNut:
    def __init__(self, radius, thick, screw=None):
        '''
        copied from the bob nut from pendulum bob
        '''

        self.radius = radius
        self.thick = thick
        self.screw = screw

        if self.screw is None:
            self.screw = MachineScrew(3)

    def get_nut(self):
        segments = 20
        knobble_r = self.radius/15
        r=self.radius - knobble_r

        knobble_angle = knobble_r*2/r

        nut = cq.Workplane("XY").moveTo(r,0)

        d_a = math.pi*2 / segments

        for i in range(segments):
            angle = d_a * i
            start = polar(angle, r)
            nobble_start = polar(angle + d_a - knobble_angle, r)
            nobble_end = polar(angle + d_a, r)
            nut = nut.radiusArc(nobble_start,-r)
            nut = nut.radiusArc(nobble_end, -knobble_r)
        #used to add 0.25 to the radius - do I want to reduce this?
        nut = nut.close().extrude(self.thick).faces(">Z").workplane().circle(self.screw.metric_thread/2 + 0.25).cutThruAll()


        nut_space=self.screw.get_nut_cutter(nyloc=True).translate((0, 0, self.thick - self.screw.get_nut_height()))

        nut = nut.cut(nut_space)
        return nut

class RollingBallEscapement:
    '''
    Congreve rolling ball knock-off

    Idea: new "loose minute wheel" option where the hands are fixed to the minute rod and the wheel has a clutch like a smiths clock or cuckoo
    could try an actual spring or stick with the split washer

    then I could have two dials, one for minutes and one for hours without having to mess about with motino works on the front of the clock, the dials could even be printed as part
    of the front plate!
    '''


    def __init__(self, ball_diameter=20, tray_wide=250, tray_deep=150, spacing=8.75):
        self.ball_diameter = ball_diameter
        self.tray_wide = tray_wide
        self.tray_deep = tray_deep
        #space between the centre zigzags
        self.spacing = spacing

        '''
        Plan for the track:
        a base peice, which is just flat
        the track peice, with gap for marble
        two top holder peices which also help the marble aroudn corners
        do I do the peices with the bearings in separately? 
        '''

        self.track_wide = self.ball_diameter * 0.5
        #make track thick enought that the ball won't stick through the bottom. original plan was to put a solid layer below it
        r = self.ball_diameter / 2
        l = self.track_wide
        sagitta = r - math.sqrt(r ** 2 - 0.25 * l ** 2)
        self.track_thick = sagitta + 1
        centre_above_track = r - sagitta

        self.track_top_thick = min(3, centre_above_track)

        track_top_sagitta = sagitta + self.track_top_thick

        track_top_l = 2*math.sqrt(2*r*track_top_sagitta - track_top_sagitta**2)
        self.track_top_track_width = track_top_l

        self.track_base_thick = 2

        self.track = None
        self.track_base = None
        self.track_top = None
        self.track_bearing_holders = None

        #get radius at corners for the top of the track holder

        self.rods = MachineScrew(3, countersunk=True)

        self.arbor_rod = MachineScrew(3, countersunk=False)


        self.gen_track_parts()

        self.arm_thick = 8
        self.inner_arm_length = 40
        self.wiggle_room = 0.4

    def get_period(self):
        # this is based off a real clock with a period of 12s. I need to confirm mine is too
        return 12.0

    def get_track(self):
        return self.track

    def get_track_assembled(self):
        assembly = self.track
        assembly = assembly.add(self.track_top.translate((0,0,self.track_thick)))
        assembly = assembly.add(self.track_base.translate((0,0, -self.track_base_thick)))

        return assembly

    def get_escape_wheel_screw_cutter(self):
        screw_z = self.arm_thick*1.5
        screw_cutter = self.rods.get_cutter(loose=True, ignore_head=True, sideways=True).rotate((0,0,0),(0,1,0), 90).translate((-(self.inner_arm_length + self.arm_thick*2)/2,0,screw_z))
        return screw_cutter

    def get_wheel(self):
        '''
        not really a wheel, but essentially a rotating beat-setter which will drive an arm to raise and lower half the track
        Assumes it's always out the back of the plates

        Plan: hold a pan head machine screw and use two washers with compression washer between on the outside to provide friction so it hopefully doesn't turn by itself
        then can adjust it with a screwdriver
        '''

        inner_arm_length = self.inner_arm_length
        arm_thick = self.arm_thick
        outer_length = inner_arm_length + arm_thick*2
        arm = cq.Workplane("XY").rect(outer_length, arm_thick).extrude(arm_thick)



        arm_top_z = arm_thick + arm_thick

        arm = arm.faces(">Z").workplane().pushPoints([(-inner_arm_length/2-arm_thick/2, 0), (inner_arm_length/2+arm_thick/2, 0)]).rect(arm_thick, arm_thick).extrude(arm_thick)



        arm = arm.cut(self.get_escape_wheel_screw_cutter())

        #nut space slightly deeper than needed so that the top part can slide smoothly over
        fixing_cutter = self.arbor_rod.get_cutter(ignore_head=True, self_tapping=True).union(self.arbor_rod.get_nut_cutter(half=False)
                                                                                             .translate((0,0,arm_thick-self.arbor_rod.get_nut_height(half=True)-0.5)))

        arm = arm.cut(fixing_cutter)

        return arm

    def get_rate_setter(self):
        '''
        this is the bit which is on the threaded rod of the escape wheel, adjusting it will adjust the rate (in theory)

        Plan is it will have a hole on teh end which can take a small machine screw that will fix to the top of the arm (with a bearing)
        and sideways it will have a slotted in nut (might actually use teh square ones at last?) so it can be adjusted
        '''


        r = self.arm_thick/2 + 5

        rate_setter = cq.Workplane("XY").circle(r).extrude(self.arm_thick*3)

        rate_setter = rate_setter.cut(cq.Workplane("XY").rect(r*2, self.arm_thick+self.wiggle_room).extrude(self.arm_thick))
        rate_setter = rate_setter.cut(self.rods.get_cutter(ignore_head=True, self_tapping=True).translate((0,0, self.arm_thick*1.5 + self.rods.get_rod_cutter_r(loose=True)+1)))
        rate_setter = rate_setter.cut(self.get_escape_wheel_screw_cutter())

        #TODO slot for square nut

        return rate_setter


    def gen_track_parts(self):
        '''
        Generates track, with a marble run cut out of it, a top track which beefs up the marble run and provides more strenght
        and a bottom track which makes the whole thing more rigid (hopefully)
        TODO bearings
        TODO make the start/end lengths shorter and work out where the lever arms will go

        '''

        tray_edge_space = 10

        tray_wide = self.tray_wide# - tray_edge_space
        tray_deep = self.tray_deep - tray_edge_space
        track_wide = self.track_wide
        track_cutter_thick = self.track_thick*10
        # tray = cq.Workplane("XY").rect(self.tray_wide, self.tray_deep).extrude(track_thick)



        inner_radius = 2
        #this is how far apart the pivot points are from each other
        centre_pivots_distance = track_wide*2 + inner_radius*4 + self.spacing
        #edge_pivots_distance = centre_pivots_distance*1.25
        edge_pivots_distance = centre_pivots_distance * 1.5

        # top tray so the ball doesn't fly off at teh first corner, but don't want to print a massively thick tray for the whole thing
        # for now get it up to half the ball diameter, could make thinner later
        track_top_thick = self.track_top_thick  # self.ball_diameter - track_thick

        #points at the front (I think?)
        zigzags = floor(((tray_wide-tray_edge_space*2) - 2 * edge_pivots_distance) / centre_pivots_distance) + 2

        '''
        idea for improvement - place the points where the track curves (pivot point being centre of the circle) and just join them up with a start and end,
        then I can more easily have different angles for the start and end
        
        '''
        pivot_from_edge = track_wide + inner_radius + tray_edge_space
        #why did I make these different to start with?
        #asnwer - because the pivot point is only the centre of the radius which the track takes
        #but something is wrong because it behaves the same
        track_start_from_edge = tray_edge_space# 10 # 5
        pivot_from_front_edge = tray_edge_space#10

        #radius of the circle that is added around the pivot
        track_top_radius_from_pivot_point = inner_radius + track_wide / 2 + self.track_top_track_width / 2

        track_cutter = cq.Workplane("XY")
        track_top_cutter = cq.Workplane("XY")
        base_cutter = cq.Workplane("XY")

        outline = cq.Workplane("XY").sketch()


        front_pivot_points = []
        back_pivot_points = []

        #pretty sure this is the first "proper" zigzag end point at the back
        back_start_x = -(zigzags - 2) / 2 * centre_pivots_distance

        front_y = -self.tray_deep/2 + pivot_from_edge
        back_y =  self.tray_deep/2 - pivot_from_edge
        for i in range(zigzags-1):
            back_x = back_start_x + centre_pivots_distance * i
            back_pivot_points.append((back_x, back_y))
            if i < zigzags -2:
                front_pivot_points.append((back_x + centre_pivots_distance/2, front_y))

        #and add in teh ends
        # front_pivot_points.insert(0, (front_pivot_points[0][0] - edge_pivots_distance/2 - centre_pivots_distance/2,front_y))
        # front_pivot_points.append((front_pivot_points[-1][0] + edge_pivots_distance/2 + centre_pivots_distance/2, front_y))
        front_pivot_points.insert(0, (front_pivot_points[0][0] -  centre_pivots_distance, front_y))
        front_pivot_points.append((front_pivot_points[-1][0] + centre_pivots_distance, front_y))

        #since these two "pivot" points aren't actually pivoted around, is it worth scrapping this and just making them track end points?
        #or was this designed so the track can also end at the front?
        # I could enforce the track ending at the back
        # track can only end at the back because we add in the back ones at the edge distance here:
        back_pivot_points.insert(0, (back_pivot_points[0][0] - edge_pivots_distance, back_y))
        back_pivot_points.append((back_pivot_points[-1][0] + edge_pivots_distance, back_y))

        #plan: add None into first and last back pivots, then below we can just check if it's none, and if it is, use the right track end point?
        #or do we just abuse the "pivot point" as an end point?
        #ah - because we carefully calculate the angles to get the curves exactly right, that would require another set of logic, so it really is easier to
        #treat it as a fake pivot point

        #debug
        # for pivot in front_pivot_points + back_pivot_points:
        #     cutter = cutter.add(cq.Workplane("XY").circle(inner_radius).extrude(track_deep).translate(pivot))
        previous_f2b_straight_section_angle = None
        previous_f2b_straight_section_centre = None
        for i, front_pivot in enumerate(front_pivot_points):
            back_pivot = back_pivot_points[i]
            next_back_pivot = back_pivot_points[i+1]
            x = inner_radius + track_wide / 2


            track_top_cutter = track_top_cutter.union(cq.Workplane("XY").circle(track_top_radius_from_pivot_point).extrude(track_top_thick).translate(front_pivot))

            if i > 0:
                track_top_cutter = track_top_cutter.union(cq.Workplane("XY").circle(track_top_radius_from_pivot_point).extrude(track_top_thick).translate(back_pivot))

            #from last back to front
            b2f_distance = np.linalg.norm(np.subtract(back_pivot, front_pivot))
            b2f_diff = np.subtract(front_pivot, back_pivot)

            b2f_straight_section_length = 2 * math.sqrt((b2f_distance**2)/4 - x**2)
            b2f_straight_section_centre = average_of_two_points(back_pivot, front_pivot)
            b2f_straight_section_angle = math.atan2(b2f_diff[1], b2f_diff[0])+math.acos(2*x/b2f_distance)

            line_from_last_back_to_front = cq.Workplane("XY").rect(track_wide, b2f_straight_section_length).extrude(track_cutter_thick).rotate((0,0,0), (0,0,1), rad_to_deg(b2f_straight_section_angle)).translate(b2f_straight_section_centre)

            track_cutter = track_cutter.union(line_from_last_back_to_front)
            # if i == 0:
            #     base_cutter = base_cutter.union(line_from_last_back_to_front)

            #from front to next back
            f2b_distance = np.linalg.norm(np.subtract(front_pivot, next_back_pivot))
            f2b_diff = np.subtract(next_back_pivot, front_pivot)
            f2b_straight_section_length = 2 * math.sqrt((f2b_distance ** 2) / 4 - x ** 2)
            f2b_straight_section_centre = average_of_two_points(front_pivot, next_back_pivot)
            #-ve x this time (same as negative angle)
            f2b_straight_section_angle = math.atan2(f2b_diff[1], f2b_diff[0]) - math.acos(2 * x / f2b_distance)

            line_from_front_to_next_back = cq.Workplane("XY").rect(track_wide, f2b_straight_section_length).extrude(track_cutter_thick).rotate((0, 0, 0), (0, 0, 1), rad_to_deg(f2b_straight_section_angle)).translate(f2b_straight_section_centre)

            track_cutter = track_cutter.union(line_from_front_to_next_back)

            # if i == len(front_pivot_points) - 1:
            #     base_cutter = base_cutter.union(line_from_front_to_next_back)

            front_right = np.add(front_pivot, polar(f2b_straight_section_angle, inner_radius))
            front_left = np.add(front_pivot, polar(b2f_straight_section_angle+math.pi, inner_radius))

            #front curve
            circle = cq.Workplane("XY").circle(inner_radius + track_wide).circle(inner_radius).extrude(track_cutter_thick).translate(front_pivot)
            circle_cutter = cq.Workplane("XY").moveTo(b2f_straight_section_centre[0],b2f_straight_section_centre[1]).lineTo(f2b_straight_section_centre[0], f2b_straight_section_centre[1])\
                .lineTo(front_right[0], front_right[1]).lineTo(front_left[0], front_left[1]).close().extrude(track_cutter_thick)
            # return circle_cutter
            # cutter = cutter.union(circle_cutter)
            circle = circle.cut(circle_cutter)
            track_cutter = track_cutter.union(circle)

            if i > 0:
                #curve at the back left of this zigzag
                last_front_pivot = front_pivot_points[i-1]
                back_right = np.add(back_pivot, polar(b2f_straight_section_angle, inner_radius))
                back_left = np.add(back_pivot, polar(f2b_straight_section_angle+math.pi, inner_radius))

                circle = cq.Workplane("XY").circle(inner_radius + track_wide).circle(inner_radius).extrude(track_cutter_thick).translate(back_pivot)
                circle_cutter = cq.Workplane("XY").moveTo(previous_f2b_straight_section_centre[0], previous_f2b_straight_section_centre[1]).\
                    lineTo(b2f_straight_section_centre[0], b2f_straight_section_centre[1]).lineTo(back_right[0], back_right[1]).lineTo(back_left[0], back_left[1]).close().extrude(track_cutter_thick)
                # cutter = cutter.union(circle_cutter)
                track_cutter = track_cutter.union(circle.cut(circle_cutter))
            else:
                #cap off the start

                #start of the track
                start_pos = np_to_set(np.add(polar(b2f_straight_section_angle + math.pi / 2, b2f_straight_section_length / 2 + inner_radius + track_wide / 2), b2f_straight_section_centre))
                #putting circles on the corners
                outline = outline.arc(start_pos, track_wide/2 + track_start_from_edge, 0., 360.)
                outline = outline.arc(front_pivot, inner_radius + track_wide + pivot_from_front_edge, 0., 360.)
                track_cutter = track_cutter.union(get_stroke_line([b2f_straight_section_centre, start_pos],wide=track_wide, thick=track_cutter_thick))

            if i == zigzags-1:
                #cap off the end
                end_pos = np_to_set(np.add(polar(f2b_straight_section_angle + math.pi / 2, f2b_straight_section_length / 2 + inner_radius + track_wide / 2), f2b_straight_section_centre))
                outline = outline.arc(end_pos, track_wide / 2 + track_start_from_edge, 0., 360.)
                outline = outline.arc(front_pivot, inner_radius + track_wide + pivot_from_front_edge, 0., 360.)
                track_cutter = track_cutter.union(get_stroke_line([f2b_straight_section_centre, end_pos], wide=track_wide, thick=track_cutter_thick))

            previous_f2b_straight_section_angle = f2b_straight_section_angle
            previous_f2b_straight_section_centre = f2b_straight_section_centre

        # tray = tray.intersect(outline.hull().finalize().extrude(track_thick))
        # tray = outline.hull().finalize().extrude(track_thick)

        tray_outline = outline.hull().finalize()

        #.cut(cq.Workplane("XY").rect(self.tray_wide, self.tray_deep - pivot_from_edge - pivot_from_front_edge))
        self.track_top = (tray_outline.extrude(self.track_top_thick)
                         .cut(cq.Workplane("XY").rect(self.tray_wide, self.tray_deep - pivot_from_edge - pivot_from_front_edge).extrude(track_top_thick))
                         .cut(track_top_cutter))
        try:
            self.track_top = self.track_top.edges("|Z").fillet(self.track_wide/2)
        except:
            print("Failed to fillet track top")

        self.track_top = self.track_top.cut(track_cutter)

        # return outline

        #plan for tray holders - decide how thick I want them, then work out what the radius should be from the pivot points and cut out circles

        # cutter = cutter.translate((0,0,self.tray_thick-track_thick))

        # return cutter.shell(0.1)

        self.track = tray_outline.extrude(self.track_thick).cut(track_cutter)

        self.track_base = tray_outline.extrude(self.track_base_thick)#.cut(base_cutter)
