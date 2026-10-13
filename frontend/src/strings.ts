// সব UI লেখা এক জায়গায় (docs/SPEC.md ৯), যাতে বাংলা বা ইংরেজি বদলানো সহজ হয়।
import type { AlgorithmName, Day, HotspotType, ProfileName, Status } from "./types";

export const strings = {
  appTitle: "ঢাকা Smart Route Finder",
  appSubtitle: "৭টা search algorithm, ঢাকার আসল রাস্তায়",
  theme: { light: "Light", dark: "Dark", toggle: "Theme বদলাও" },

  mode: {
    title: "Map এ click করলে",
    route: "Route ঠিক করো",
    blockade: "অবরোধ দাও",
    workzone: "খোঁড়াখুঁড়ি দাও",
    hint: {
      route: "প্রথম click শুরু, দ্বিতীয় click গন্তব্য। Marker টেনে সরানো যায়।",
      blockade: "কোনো মোড়ে click করো: সেটা বন্ধ (লাল ✕)। আবার click করলে খুলে যায়।",
      workzone: "কোনো রাস্তায় click করো: সেখানে খোঁড়াখুঁড়ি (কমলা দাগ)। দাগে click করলে মুছে যায়।",
    },
    clearBlockades: "সব অবরোধ মুছো",
    clearWorkzones: "সব খোঁড়াখুঁড়ি মুছো",
  },

  route: {
    title: "যাত্রা",
    start: "শুরু",
    goal: "গন্তব্য",
    notSet: "map এ click করো",
    presets: "Demo route",
    swap: "উল্টাও",
    reset: "মুছো",
  },

  scenario: {
    title: "শহরের অবস্থা",
    time: "রওনার সময়",
    day: "দিন",
    rain: "বৃষ্টি",
    rainNone: "বৃষ্টি নেই",
    hoursSinceRain: "বৃষ্টি থেমেছে",
    rainOngoing: "এখনও হচ্ছে",
    hoursAgo: (h: number) => `${h} ঘণ্টা আগে`,
    month: "মাস",
    monsoon: "বর্ষাকাল",
    profile: "যাত্রী",
  },

  algorithms: {
    title: "Algorithm",
    compareAll: "সব তুলনা করো",
    optimal: "সবসময় সবচেয়ে কম cost এর পথ দেয়",
    notOptimal: "Optimal না",
    costBlind: "cost দেখে না, তাই দাগ কাটা লাইন",
  },

  animation: {
    title: "Animation",
    play: "চালাও",
    pause: "থামাও",
    replay: "আবার",
    skip: "শেষে যাও",
    speed: "গতি",
    perSecond: "node/সেকেন্ড",
    step: "ধাপ",
  },

  status: {
    found: "পাওয়া গেছে",
    not_found: "পথ নেই",
    limit_reached: "Limit এ থেমেছে",
    timeout: "সময় শেষ",
  } satisfies Record<Status, string>,

  results: {
    title: "ফলাফল",
    show: "দেখাও",
    hide: "লুকাও",
    algorithm: "Algorithm",
    status: "অবস্থা",
    cost: "Cost (মিনিট)",
    ratio: "Cost ÷ সেরা",
    ratioHelp: "Optimal algorithm (UCS, A* বা Bidirectional) এর cost দিয়ে ভাগ; ১.০০ মানে optimal",
    distance: "দূরত্ব (km)",
    expanded: "Node expanded",
    frontier: "সর্বোচ্চ frontier",
    runtime: "সময় (ms)",
    empty: "শুরু আর গন্তব্য বাছাই করলে এখানে ফল আসবে।",
    best: "সবচেয়ে কম cost",
    notOptimalMark: "এই algorithm optimal না",
  },

  hover: {
    road: "রাস্তা",
    unnamed: "নামহীন রাস্তা",
    base: "Free-flow সময়",
    traffic: "F_traffic",
    rain: "F_rain",
    work: "F_work",
    uncertainty: "U (অনিশ্চয়তা)",
    risk: "R (ঝুঁকি)",
    cost: "এই অংশের cost",
    minutes: "মিনিট",
  },

  legend: { title: "চিহ্ন", hotspots: "Hotspot layer", start: "শুরু", goal: "গন্তব্য", blocked: "অবরোধ", work: "খোঁড়াখুঁড়ি" },

  trip: {
    title: "যাত্রা simulation",
    follow: "কোন route ধরে চলবে",
    start: "যাত্রা শুরু",
    needRoute: "আগে একটা route খুঁজে নাও।",
    hint: "চলার মাঝে অবরোধ দাও, বৃষ্টি বাড়াও বা খোঁড়াখুঁড়ি দাও: route নিজে থেকে বদলাবে।",
    clock: "ঘড়ি",
    departed: "রওনা",
    elapsed: "পার হলো",
    remaining: "বাকি",
    minutes: "মিনিট",
    pause: "থামাও",
    resume: "চলো",
    stop: "যাত্রা শেষ করো",
    speed: "গতি",
    perSecond: "মিনিট/সেকেন্ড",
    replanning: "নতুন route খোঁজা হচ্ছে…",
    arrived: "গন্তব্যে পৌঁছেছে",
    replans: (n: number) => `${n} বার route বদলেছে`,
    oldRoute: "পুরনো route",
    newRoute: "নতুন route",
    brightLine: "উজ্জ্বল লাইন",
    close: "বন্ধ করো",
    reason: {
      blocked_node_on_path: "সামনে অবরোধ! নতুন route নেওয়া হলো।",
      impassable_edge_on_path: "সামনের রাস্তা বন্ধ (পানি জমেছে বা এই যাত্রীর জন্য বন্ধ)। নতুন route নেওয়া হলো।",
      better_route_found: "নতুন অবস্থায় আরও ভালো route পাওয়া গেছে।",
      no_change: "অবস্থা বদলেছে, তবু এই route ই সবচেয়ে ভালো।",
      no_route: "গন্তব্যে যাওয়ার কোনো খোলা পথ নেই। যাত্রা থামানো হলো।",
      error: "Route আবার হিসাব করা গেল না",
    },
    delta: (d: number) => (d >= 0 ? `বাকি পথের cost ${d.toFixed(1)} মিনিট বেশি` : `বাকি পথের cost ${(-d).toFixed(1)} মিনিট কম`),
    newCost: (c: number) => `নতুন route এ বাকি cost ${c.toFixed(1)} মিনিট`,
  },

  loading: "হিসাব চলছে…",
  errors: {
    network: "Backend এর সাথে যোগাযোগ হচ্ছে না। backend/ থেকে uvicorn চালু আছে কিনা দেখো।",
    server: "Backend error",
    snap: "এই জায়গার কাছে কোনো রাস্তা খুঁজে পাওয়া যায়নি",
  },
  warnings: "সতর্কতা",
};

export const algorithmLabels: Record<AlgorithmName, string> = {
  astar: "A*",
  ucs: "UCS",
  bidirectional: "Bidirectional",
  greedy: "Greedy",
  bfs: "BFS",
  dfs: "DFS",
  ids: "IDS",
};

export const dayLabels: Record<Day, string> = {
  SAT: "শনিবার",
  SUN: "রবিবার",
  MON: "সোমবার",
  TUE: "মঙ্গলবার",
  WED: "বুধবার",
  THU: "বৃহস্পতিবার",
  FRI: "শুক্রবার",
};

export const monthLabels = [
  "জানুয়ারি", "ফেব্রুয়ারি", "মার্চ", "এপ্রিল", "মে", "জুন",
  "জুলাই", "আগস্ট", "সেপ্টেম্বর", "অক্টোবর", "নভেম্বর", "ডিসেম্বর",
];

export const profileLabels: Record<ProfileName, { name: string; help: string }> = {
  general: { name: "সাধারণ যাত্রী", help: "সময় সবচেয়ে গুরুত্বপূর্ণ" },
  ambulance: { name: "Ambulance", help: "মাঝারি jam এ উল্টো lane; পানি জমা রাস্তা এড়ায়" },
  meeting: { name: "জরুরি meeting", help: "অনিশ্চিত রাস্তা (অবরোধ-প্রবণ) এড়ায়" },
  night_solo: { name: "রাতে একা যাত্রী", help: "ছিনতাই ও দুর্ঘটনার hotspot এড়ায়" },
  bus_truck: { name: "Bus/truck", help: "Terminal এলাকায় চাঁদাবাজির দেরি" },
};

export const hotspotLabels: Record<HotspotType, { name: string; icon: string }> = {
  flood: { name: "জলাবদ্ধতা", icon: "💧" },
  blockade: { name: "অবরোধ-প্রবণ", icon: "📢" },
  crime: { name: "ছিনতাই", icon: "⚠️" },
  accident: { name: "দুর্ঘটনা", icon: "💥" },
  terminal: { name: "Terminal", icon: "🚌" },
};

export const presetRoutes = [
  { name: "Mirpur 10 → Dhaka Medical College", start: [23.8069, 90.3687], goal: [23.7259, 90.3976] },
  { name: "Uttara → Motijheel", start: [23.8735, 90.4004], goal: [23.7300, 90.4180] },
  { name: "Mohammadpur → Gulshan 1", start: [23.7570, 90.3617], goal: [23.7808, 90.4168] },
] as const;
