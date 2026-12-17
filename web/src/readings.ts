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
  processes: GpuProcessReading[];
};

export type SystemMemoryReading = {
  used_bytes: number;
  total_bytes: number;
};

export type Readings = {
  system_memory: SystemMemoryReading;
  cards: CardReading[];
};
