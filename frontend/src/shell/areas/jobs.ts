import type { Area } from "../area";

/** Jobs, with one job and what was put aside. */
export const jobs = {
  jobs: {
    path: "jobs",
    title: "Jobs",
    words: "find new inbox shortlisted dismissed put aside",
    place: "jobs",
    load: () => import("../../screens/jobs/Find"),
  },
} satisfies Area;
