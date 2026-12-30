import type { Area } from "../area";

/** Profile, how the papers look and are written, and what I look for. */
export const profile = {
  profile: {
    path: "profile",
    title: "Profile",
    words: "my cv career",
    place: "cv",
    load: () => import("../../screens/profile/ProfilePage"),
  },
  facts: {
    path: "profile/facts",
    title: "Is this true?",
    words: "check facts verify",
    place: "cv",
    parent: "profile",
    load: () => import("../../screens/profile/Facts"),
  },
  import: {
    path: "profile/import",
    title: "Bring in an old CV",
    words: "import paste",
    place: "cv",
    parent: "profile",
    load: () => import("../../screens/profile/Import"),
  },
  questions: {
    path: "profile/questions",
    title: "Questions about my profile",
    words: "questions gaps ask answer",
    place: "cv",
    parent: "profile",
    load: () => import("../../screens/profile/ProfileQuestions"),
  },
  templates: {
    path: "templates",
    title: "How my papers look",
    words: "templates layout",
    place: "cv",
    load: () => import("../../screens/templates/Papers"),
  },
  look: {
    path: "templates/:id",
    title: "How my papers look",
    place: "cv",
    parent: "templates",
    load: () => import("../../screens/templates/Look"),
  },
  writing: {
    path: "preferences/writing",
    title: "How to write for me",
    words: "preferences tone",
    place: "cv",
    load: () => import("../../screens/preferences/Writing"),
  },
  preferences: {
    path: "preferences",
    title: "What I look for",
    words: "preferences",
    place: "jobs",
    load: () => import("../../screens/preferences/LookFor"),
  },
} satisfies Area;
