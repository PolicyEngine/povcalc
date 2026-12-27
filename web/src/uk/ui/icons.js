// The UK app's icon vocabulary: one key per concept, mapped to a lucide
// component. Components pass keys (strings) to Icon / IconBadge, so a
// concept keeps the same picture on every tab. This is the only UI file
// that imports lucide-react; a tab that needs a concept missing here may
// import a lucide component itself and pass it as icon={Component}.
import {
  Accessibility,
  Anchor,
  Armchair,
  ArrowDown,
  ArrowDownToLine,
  ArrowDownUp,
  ArrowLeft,
  ArrowRight,
  ArrowRightLeft,
  ArrowUp,
  ArrowUpRight,
  ArrowUpToLine,
  Baby,
  BadgeCheck,
  Ban,
  Banknote,
  BookOpen,
  BookText,
  Boxes,
  Braces,
  Briefcase,
  BriefcaseBusiness,
  Building2,
  CalendarClock,
  CalendarDays,
  ChartBar,
  ChartLine,
  ChartNoAxesColumn,
  ChartNoAxesColumnDecreasing,
  ChartSpline,
  Check,
  ChevronDown,
  ChevronRight,
  CircleAlert,
  CircleCheck,
  CircleDashed,
  CircleOff,
  CircleSlash,
  CircleX,
  Clock,
  Code,
  Coins,
  Compass,
  Copy,
  Cpu,
  Database,
  Diff,
  Download,
  Earth,
  EqualApproximately,
  ExternalLink,
  Eye,
  EyeOff,
  FileCode2,
  FileSpreadsheet,
  FileText,
  Fingerprint,
  Flag,
  Flame,
  FlaskConical,
  Gauge,
  Gavel,
  GitBranch,
  GitCompareArrows,
  Github,
  Globe,
  Group,
  HandCoins,
  HandHeart,
  HardDrive,
  Hash,
  History,
  House,
  Inbox,
  Info,
  KeyRound,
  Landmark,
  Layers,
  LayoutDashboard,
  Library,
  Lightbulb,
  Link2,
  ListChecks,
  ListFilter,
  ListOrdered,
  LoaderCircle,
  Lock,
  LockOpen,
  Map as MapIcon,
  MapPin,
  MapPinned,
  MessageSquareDashed,
  MessageSquareText,
  Milestone,
  Minus,
  Package,
  PackageCheck,
  Pencil,
  Percent,
  PoundSterling,
  Receipt,
  ReceiptText,
  RefreshCw,
  RotateCcw,
  Ruler,
  Scale,
  Scaling,
  Scissors,
  Settings2,
  Shapes,
  ShieldCheck,
  ShoppingBasket,
  Sigma,
  SlidersHorizontal,
  Split,
  Table,
  Tag,
  Target,
  Telescope,
  TrendingUp,
  TriangleAlert,
  UserRound,
  Users,
  UsersRound,
  Wallet,
  WandSparkles,
  Wrench,
  X,
  Zap,
} from "lucide-react";
import { presetFamily } from "../lib/ukData.js";

/** Concept key -> lucide component. */
export const UK_ICONS = Object.freeze({
  // Navigation and shell
  tabOverview: LayoutDashboard,
  tabExplore: SlidersHorizontal,
  tabDecompose: Layers,
  tabInflation: TrendingUp,
  tabVerification: ShieldCheck,
  tabReference: Target,
  tabMethods: BookOpen,
  code: Github,
  country: Globe,
  year: CalendarDays,

  // Measure families and presets
  relative: Percent,
  absolute: Anchor,
  statutory: Gavel,
  alternative: Shapes,
  counterfactual: GitBranch,
  custom: Wrench,
  measure: Gauge,
  smc: Scale,
  mis: ReceiptText,
  destitution: HandCoins,
  fuelPoverty: Flame,
  deprivation: ShoppingBasket,
  persistence: History,
  scotland: Landmark,

  // Housing cost basis, income, threshold
  bhc: Banknote,
  ahc: House,
  mortgageCapital: KeyRound,
  income: Wallet,
  marketIncome: BriefcaseBusiness,
  stateSupport: HandHeart,
  taxes: Receipt,
  costs: Coins,
  threshold: Ruler,
  median: ChartNoAxesColumn,
  equivalence: Scaling,
  anchor: Anchor,
  unit: Group,
  poundWeek: PoundSterling,

  // People and places
  allPeople: Users,
  children: Baby,
  workingAge: Briefcase,
  pensioners: Armchair,
  disability: Accessibility,
  inWork: BriefcaseBusiness,
  familyType: UsersRound,
  tenure: KeyRound,
  nation: Flag,
  region: MapPin,
  geography: MapIcon,
  peopleCount: UserRound,

  // Depth, decompositions, inflation
  deepPoverty: ArrowDownToLine,
  nearPoverty: ArrowUpToLine,
  povertyGap: Sigma,
  coverage: CircleDashed,
  decompBridge: ArrowRightLeft,
  decompShapley: Split,
  decompWaterfall: ChartNoAxesColumnDecreasing,
  decompMarginal: Diff,
  decompTrend: ChartSpline,
  step: ChevronRight,
  lineFixed: Lock,
  lineFloating: LockOpen,
  inflation: TrendingUp,
  indexHbai: BadgeCheck,
  indexCpi: Tag,
  indexCpih: House,
  indexRpi: Receipt,
  indexAwe: BriefcaseBusiness,
  upratingFactor: Percent,
  official: BadgeCheck,
  projection: CalendarClock,

  // Verification, targets, methods, data
  pass: CircleCheck,
  flag: Flag,
  pending: Clock,
  gate: ShieldCheck,
  audit: ListChecks,
  benchmark: GitCompareArrows,
  versionPin: Fingerprint,
  target: Target,
  milestone: Milestone,
  repealed: Ban,
  gap: ArrowDownUp,
  methods: BookOpen,
  document: FileText,
  steps: ListOrdered,
  approximation: EqualApproximately,
  parameters: Settings2,
  published: Landmark,
  source: Library,
  dataSource: Database,
  dataSynthetic: FlaskConical,
  dataLocal: HardDrive,
  buildTime: Package,
  live: Zap,
  withheld: EyeOff,
  referenceOnly: BookText,
  contextOnly: Eye,
  differentlyDefined: ArrowRightLeft,
  licence: KeyRound,

  // Actions and states
  download: Download,
  copy: Copy,
  copied: Check,
  link: Link2,
  codeExport: Code,
  python: FileCode2,
  stata: FileSpreadsheet,
  external: ExternalLink,
  arrowRight: ArrowRight,
  arrowLeft: ArrowLeft,
  arrowCorner: ArrowUpRight,
  chevronDown: ChevronDown,
  chevronRight: ChevronRight,
  close: X,
  reset: RotateCcw,
  edit: Pencil,
  guided: WandSparkles,
  allControls: SlidersHorizontal,
  filter: ListFilter,
  table: Table,
  chartBar: ChartBar,
  chartLine: ChartLine,
  about: Info,
  info: Info,
  warning: TriangleAlert,
  error: CircleAlert,
  retry: RefreshCw,
  loading: LoaderCircle,
  empty: Inbox,
  deltaUp: ArrowUp,
  deltaDown: ArrowDown,
  deltaFlat: Minus,
  fallback: CircleDashed,

  // Story steps and takeaways
  takeaway: Lightbulb,
  stepHowMany: Users,
  stepWho: UsersRound,
  stepWhere: MapPinned,
  stepTargets: Target,
  stepLenses: Telescope,
  stepDeeper: Compass,
  stepOverTime: ChartLine,

  // Statuses
  fail: CircleX,
  explained: MessageSquareText,
  unexplained: MessageSquareDashed,
  notComparable: CircleSlash,
  notComputed: CircleOff,
  legOnly: Scissors,

  // Dataset and model facts
  checksum: Hash,
  enginePy: Braces,
  engineUk: Cpu,
  engineCore: Boxes,
  release: Package,
  build: PackageCheck,
  households: House,

  // Benchmark dimensions and views
  headline: Gauge,
  thresholds: Ruler,
  medians: ChartNoAxesColumn,
  showTable: Table,

  // Places, tenure and family types
  uk: Earth,
  social: Building2,
  privateRent: KeyRound,
  owner: House,
  lone: UserRound,
  couple: Users,
  single: UserRound,
  withChildren: Baby,
});

/** Tab id -> icon key. */
export const TAB_ICONS = Object.freeze({
  overview: "tabOverview",
  explore: "tabExplore",
  decompose: "tabDecompose",
  inflation: "tabInflation",
  verification: "tabVerification",
  reference: "tabReference",
  methods: "tabMethods",
});

const has = (key) => typeof key === "string" && key in UK_ICONS;

/** presetFamily() id -> icon key. */
export function familyIcon(familyId) {
  return ["relative", "absolute", "statutory", "alternative", "counterfactual"]
    .includes(familyId)
    ? familyId
    : "measure";
}

/** Preset key -> icon key. */
export function presetIcon(presetKey) {
  if (typeof presetKey !== "string" || !presetKey) return "measure";
  const k = presetKey.toLowerCase();
  if (k.includes("smc")) return "smc";
  if (k.includes("mis")) return "mis";
  if (k.includes("destitut")) return "destitution";
  if (k.includes("energy") || k.includes("fuel")) return "fuelPoverty";
  if (k.includes("scotland") || k.includes("cpa")) return "statutory";
  if (k.startsWith("pre_tax")) return "counterfactual";
  if (k.includes("absolute")) return "absolute";
  if (k.includes("relative")) return "relative";
  return familyIcon(presetFamily(presetKey));
}

const GROUP_ICONS = {
  all: "allPeople",
  child: "children",
  children: "children",
  working_age: "workingAge",
  pensioner: "pensioners",
  pensioners: "pensioners",
  disability: "disability",
  disabled: "disability",
  in_work: "inWork",
  working: "inWork",
};

/** UK_GROUPS id or universe value -> icon key. */
export function groupIcon(groupId) {
  return GROUP_ICONS[groupId] || "allPeople";
}

const BASIS_ICONS = {
  bhc: "bhc",
  none: "bhc",
  ahc: "ahc",
  hbai: "ahc",
  hbai_plus_mortgage_capital: "mortgageCapital",
};

/** Housing-cost basis -> icon key. */
export function basisIcon(basis) {
  return BASIS_ICONS[basis] || "bhc";
}

const BREAKDOWN_ICONS = {
  group: "allPeople",
  country: "nation",
  region: "region",
  tenure: "tenure",
  family: "familyType",
  work: "inWork",
};

/** UK_BREAKDOWNS id -> icon key. */
export function breakdownIcon(id) {
  return BREAKDOWN_ICONS[id] || "allPeople";
}

const DECOMP_ICONS = {
  bridge: "decompBridge",
  shapley: "decompShapley",
  waterfall: "decompWaterfall",
  marginal: "decompMarginal",
  trend: "decompTrend",
};

/** DECOMP_MODES id -> icon key. */
export function decompIcon(mode) {
  return DECOMP_ICONS[mode] || "tabDecompose";
}

const INDEX_ICONS = {
  hbai_deflator: "indexHbai",
  cpi: "indexCpi",
  cpih: "indexCpih",
  rpi: "indexRpi",
  awe: "indexAwe",
};

/** Inflation index key -> icon key. */
export function indexIcon(indexKey) {
  return INDEX_ICONS[indexKey] || "inflation";
}

const STATUS_ICONS = {
  pass: "pass",
  passed: "pass",
  failed: "fail",
  flag: "flag",
  explained: "explained",
  unexplained: "unexplained",
  context: "contextOnly",
  notComparable: "notComparable",
  notComputed: "notComputed",
  differentlyDefined: "differentlyDefined",
  referenceOnly: "referenceOnly",
  approximation: "approximation",
  legOnly: "legOnly",
  projection: "projection",
  noPublished: "projection",
  finalTarget: "target",
  interimTarget: "milestone",
  repealed: "repealed",
  inForce: "pass",
  official: "official",
  fixedLine: "lineFixed",
  floatingLine: "lineFloating",
  withheld: "withheld",
  pending: "pending",
  buildTime: "buildTime",
  live: "live",
};

/** StatusChip status -> icon key. */
export function statusIcon(status) {
  return STATUS_ICONS[status] || "info";
}

const DIMENSION_ICONS = {
  all: "benchmark",
  headline: "headline",
  thresholds: "thresholds",
  children: "children",
  tenure: "tenure",
  region: "region",
  country: "nation",
  family: "familyType",
  family_type: "familyType",
  median: "medians",
  medians: "medians",
  working_age: "workingAge",
  pensioners: "pensioners",
};

/** Benchmark dimension -> icon key. */
export function dimensionIcon(dim) {
  return DIMENSION_ICONS[dim] || "benchmark";
}

const WIZARD_STEP_ICONS = ["measure", "ahc", "income", "threshold", "geography"];

/** Wizard step index (0 based) -> icon key. */
export function wizardStepIcon(index) {
  return WIZARD_STEP_ICONS[index] || "step";
}

// Breakdown codes by pattern, first match wins.
const CODE_PATTERNS = [
  [/child/, "withChildren"],
  [/pension/, "pensioners"],
  [/couple/, "couple"],
  [/lone/, "lone"],
  [/single/, "single"],
  [/social|council|housing_assoc/, "social"],
  [/private/, "privateRent"],
  [/own|mortgage/, "owner"],
  [/england|scotland|wales|northern/, "nation"],
  [/^uk$|_uk$|^uk_|united_kingdom/, "uk"],
];

/** Breakdown code (EAST_OF_ENGLAND, SOCIAL_RENTED, ...) -> icon key. */
export function codeIcon(code) {
  if (code == null || code === "") return "fallback";
  const k = String(code).toLowerCase();
  for (const [re, key] of CODE_PATTERNS) {
    if (re.test(k)) return key;
  }
  return "fallback";
}

const DATA_MODE_ICONS = {
  synthetic: "dataSynthetic",
  aggregates: "dataSynthetic",
  local: "dataLocal",
  published: "dataSource",
};

/** dataModeFor() value -> icon key. */
export function dataModeIcon(mode) {
  return DATA_MODE_ICONS[mode] || "dataSource";
}

/** The lucide component for a key or component; unknown -> fallback. */
export function resolveIcon(icon) {
  if (has(icon)) return UK_ICONS[icon];
  if (icon && (typeof icon === "function" || typeof icon === "object")) {
    return icon;
  }
  return UK_ICONS.fallback;
}
