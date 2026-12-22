// Shape of GET /api/readings. Mirrors gpu_task_manager/readings.py; keep them in step.

// A GPU Process as seen on one Card; one using two Cards appears under each.
// compute_percent is null when NVIDIA reported nothing for it this second.
export type GpuProcessReading = {
  pid: number;
  name: string;
  command_line: string;
  user: string;
  vram_used_bytes: number;
  compute_percent: number | null;
};

export type CardReading = {
  index: number;
  name: string;
  utilization_percent: number;
  vram_used_bytes: number;
  vram_total_bytes: number;
  gpu_temperature_c: number;
  /** null if the Card doesn't report it; older installs may leave it out. */
  vram_temperature_c?: number | null;
  power_draw_watts: number;
  /** The live Power limit. */
  power_limit_watts: number;
  /** Supported Power limit range for this Card. */
  power_limit_min_watts: number;
  power_limit_max_watts: number;
  /** The Power limit the Card gets when the Machine starts; null if unknown. */
  boot_power_limit_watts: number | null;
  sm_clock_mhz: number;
  memory_clock_mhz: number;
  /** True only while the Card is slowing down because it is too hot. */
  thermal_throttle: boolean;
  processes: GpuProcessReading[];
};

export type SystemMemoryReading = {
  used_bytes: number;
  total_bytes: number;
};

/** A temperature turns amber at amber_c and red at red_c (inclusive). */
export type Threshold = {
  amber_c: number;
  red_c: number;
};

/** From the config file; the server sends it with every readings response. */
export type TemperatureThresholds = {
  gpu: Threshold;
  vram: Threshold;
};

/** Another Machine the page also shows; the browser reads its install at `address`. */
export type OtherMachine = {
  name: string;
  address: string;
};

export type Readings = {
  system_memory: SystemMemoryReading;
  cards: CardReading[];
  temperature_thresholds: TemperatureThresholds;
  /** True when this install can't change Power limits (read-only mode). Older installs leave it out. */
  read_only?: boolean;
  /** Other Machines the page should also show. Older installs leave it out. */
  other_machines?: OtherMachine[];
};
