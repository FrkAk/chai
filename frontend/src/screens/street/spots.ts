// Where a cat can be in the pictures, in art pixels from their left upper corner.
// scripts/art/pixelkit.py wrote it to the manifest, and a test compares them.
import type { Lot } from "./cats";

interface Spots {
  /** The row of the ledge, how far a cat walks there, and where it rests. */
  roof?: number[][];
  /** Lying on the frame above a window: its left edge and the row of the frame. */
  over?: number[][];
  /** The corner of a pane. */
  window?: number[][];
}

// prettier-ignore
export const SPOTS: Record<Lot["art"], Spots> = {
  twintowers: {"window": [[10, 49], [40, 49], [10, 67], [40, 67]], "roof": [[44, 21, 21, 21]], "over": [[7, 66], [37, 66]]},
  townhall: {"window": [[10, 58], [40, 58], [10, 72], [40, 72]], "roof": [[49, 4, 4, 4], [49, 37, 37, 37]]},
  bakery: {"window": [[13, 49], [34, 49]], "roof": [[24, 20, 20, 20]], "over": [[11, 64]]},
  citygate: {"window": [[9, 51], [41, 51], [9, 68], [41, 68]], "roof": [[40, 3, 3, 3], [40, 38, 38, 38]], "over": [[6, 67], [39, 67]]},
  stonetower: {"window": [[19, 48], [31, 48]]},
  bayhouse: {"window": [[20, 48], [30, 48], [14, 70]], "roof": [[30, 5, 35, 25]], "over": [[17, 42]]},
  lighthouse: {"window": [[10, 58], [24, 58]], "roof": [[49, 2, 22, 12]]},
  windworks: {"window": [[14, 50], [25, 50], [37, 50], [14, 66], [39, 66]], "roof": [[41, 4, 36, 14]]},
  kiln: {"window": [[10, 64], [40, 64]], "roof": [[53, 20, 38, 37]]},
  clocktower: {"window": [[10, 49], [25, 49], [40, 49], [10, 66], [40, 66]], "roof": [[25, 15, 25, 20], [39, 38, 38, 38]]},
  gable: {"window": [[13, 54], [37, 54]], "roof": [[28, 20, 20, 20]]},
  office: {"window": [[11, 48], [25, 48], [39, 48], [11, 65], [39, 65]], "roof": [[30, 8, 30, 20]], "over": [[9, 47], [23, 47], [37, 47]]},
  observatory: {"window": [[12, 62], [38, 62]], "roof": [[51, 3, 37, 37]]},
  teahouse: {"roof": [[43, 2, 38, 2], [43, 2, 38, 38]], "over": [[39, 60]]},
  plot: {"roof": [[50, 16, 26, 20]]},
};

/** Where a small one stands on the hills and on two of the Alps. */
// prettier-ignore
export const HILLS = [[51, 71], [111, 61], [171, 67], [231, 71], [291, 61], [351, 67], [50, 32], [170, 48]];
