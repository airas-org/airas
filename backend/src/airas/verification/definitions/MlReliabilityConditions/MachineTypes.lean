import MlReliabilityConditions.Types

/-! 計算機の種類の値。研究の宣言（DeclaredHardwareAndOs の machine）が、名前で指す。

OS、CPU の命令セット、論理 CPU 数、メモリと、publishedCpus は、提供元が公表している値。
recordedCpus は、提供元が公表していない CPU で、これまでの実験の記録に出たもの。新しい CPU が記録に出たら、ここに足す。
recordedKernelReleases は、これまでの実験の記録に出たカーネルのリリース。新しいリリースが記録に出たら、ここに足す。
CPU の型は、計算機が名乗る文字（/proc/cpuinfo の model name）で書く。 -/

namespace MlReliabilityConditions.MachineTypes

-- Ubicloud の runner（ラベル ubicloud-standard-8）
-- https://www.ubicloud.com/docs/github-actions-integration/runner-types （2026-12-22 に読んだ）
def ubicloudStandard8 : MachineType :=
  { osName := "Ubuntu"
    osVersion := "24.04"
    cpuArchitecture := "x86_64"
    logicalCpuCount := 8
    memoryGibibytes := 32
    gpuNames := []
    nodeCount := 1
    publishedCpus := [
      -- standard の CPU。まだ記録に出ていないので、名乗る文字と物理コア数は見込み
      { model := "AMD EPYC 9454P 48-Core Processor", physicalCoreCount := 4 },
      -- premium の CPU。job は、既定で premium に回り、混んでいると standard に落ちる
      { model := "AMD Ryzen 9 7950X3D 16-Core Processor", physicalCoreCount := 4 }]
    recordedCpus := [
      { model := "AMD Ryzen 9 9950X 16-Core Processor", physicalCoreCount := 4 }]
    recordedKernelReleases := ["6.14.0-1017-azure"] }

-- GitHub ホストの runner（ラベル ubuntu-24.04、公開リポジトリ）。CPU の型は公表していない
-- https://docs.github.com/en/actions/reference/runners/github-hosted-runners （2026-12-22 に読んだ）
def githubUbuntu2404Public : MachineType :=
  { osName := "Ubuntu"
    osVersion := "24.04"
    cpuArchitecture := "x86_64"
    logicalCpuCount := 4
    memoryGibibytes := 16
    gpuNames := []
    nodeCount := 1
    publishedCpus := []
    -- 2026-11-25 から 11-28 の実験の記録（公開リポジトリ、runner の集まり GitHub Actions、ラベル ubuntu-24.04）に出たもの
    recordedCpus := [
      { model := "AMD EPYC 7763 64-Core Processor", physicalCoreCount := 2 },
      { model := "AMD EPYC 9V45 96-Core Processor", physicalCoreCount := 2 },
      { model := "AMD EPYC 9V74 80-Core Processor", physicalCoreCount := 2 },
      { model := "Intel(R) Xeon(R) 6975P-C", physicalCoreCount := 2 }]
    recordedKernelReleases := ["7.0.0-1014-aws", "7.0.0-1017-azure", "7.0.0-1018-aws", "7.0.0-1020-azure"] }

-- GitHub ホストの runner（ラベル ubuntu-24.04、非公開リポジトリ）。CPU の型は公表していない
-- https://docs.github.com/en/actions/reference/runners/github-hosted-runners （2026-12-22 に読んだ）
def githubUbuntu2404Private : MachineType :=
  { osName := "Ubuntu"
    osVersion := "24.04"
    cpuArchitecture := "x86_64"
    logicalCpuCount := 2
    memoryGibibytes := 8
    gpuNames := []
    nodeCount := 1
    publishedCpus := []
    -- 2026-12-01 から 12-02 の実験の記録（非公開リポジトリ、runner の集まり GitHub Actions、ラベル ubuntu-24.04）に出たもの
    recordedCpus := [
      { model := "AMD EPYC 9V74 80-Core Processor", physicalCoreCount := 1 },
      { model := "Intel(R) Xeon(R) 6975P-C", physicalCoreCount := 1 }]
    recordedKernelReleases := ["7.0.0-1018-aws", "7.0.0-1020-azure"] }

-- GitHub ホストの runner（ラベル ubuntu-latest と ubuntu-26.04、非公開リポジトリ）。CPU の型は公表していない
-- https://docs.github.com/en/actions/reference/runners/github-hosted-runners （2026-12-22 に読んだ）
-- https://github.com/actions/runner-images （Available Images の表。ubuntu-latest は Ubuntu 26.04 を指す。2026-12-22 に読んだ）
def githubUbuntu2604Private : MachineType :=
  { osName := "Ubuntu"
    osVersion := "26.04"
    cpuArchitecture := "x86_64"
    logicalCpuCount := 2
    memoryGibibytes := 8
    gpuNames := []
    nodeCount := 1
    publishedCpus := []
    -- 2026-12-22 の実験の記録（非公開リポジトリ、runner の集まり GitHub Actions、ラベル ubuntu-latest）に出たもの
    recordedCpus := [
      { model := "AMD EPYC 9V45 96-Core Processor", physicalCoreCount := 1 },
      { model := "AMD EPYC 9V74 80-Core Processor", physicalCoreCount := 1 },
      { model := "Intel(R) Xeon(R) Platinum 8370C CPU @ 2.80GHz", physicalCoreCount := 1 },
      { model := "INTEL(R) XEON(R) PLATINUM 8573C", physicalCoreCount := 1 }]
    recordedKernelReleases := ["7.0.0-1024-azure"] }

/-- 公理として置く信頼性条件（UsesEnvironment.machineMatchesReturned）を認める、外部サービスの計算機の種類。 -/
def suppliedByService : List MachineType := [ubicloudStandard8, githubUbuntu2404Public, githubUbuntu2404Private, githubUbuntu2604Private]

end MlReliabilityConditions.MachineTypes
