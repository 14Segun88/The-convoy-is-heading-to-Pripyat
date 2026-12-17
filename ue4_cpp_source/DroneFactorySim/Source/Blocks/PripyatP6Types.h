#pragma once

#include "CoreMinimal.h"
#include "PripyatP6Types.generated.h"

UENUM()
enum class EP6CameraMode : uint8
{
	SoldierAK47 = 0,
	ReconMothership = 1,
	FpvGoggles43 = 2
};

USTRUCT()
struct FP6NativeConfig
{
	GENERATED_BODY()

	TArray<FString> RenderCVars;

	// Soldier
	float MaxHP = 100.f;
	float MaxArmor = 50.f;
	int32 StartMedkits = 2;
	int32 MagSize = 30;
	int32 StartReserveAmmo = 180;
	int32 MaxReserveAmmo = 300;
	int32 StartGrenades = 3;
	float FireIntervalS = 0.105f;
	float AkDamage = 38.f;
	float Gp25Damage = 240.f;
	float Gp25RadiusCm = 850.f;
	float WalkSpeed = 460.f;
	float SprintSpeed = 710.f;
	float CrouchSpeed = 260.f;
	float AdsSpeed = 410.f;
	float MouseSens = 0.14f;
	float AdsSens = 0.085f;

	// Artillery
	int32 Stage0Shells = 2;
	int32 Stage1MinShells = 5;
	int32 Stage1MaxShells = 10;
	int32 Stage2MinShells = 7;
	int32 Stage2MaxShells = 12;
	float AdjustRadiusM = 140.f;
	float AdjustWindowS = 90.f;
	float Stage0CooldownS = 3.0f;
	float FullCooldownS = 5.5f;
	float FragRadiusM = 24.f;
	float ShakeMaxRadiusM = 165.f;
	bool bAutoBarrageOnStart = false;
	float AutoBarrageIntervalS = 8.0f;
	float SectionCollapseHitRatio = 0.90f;
	int32 RapidCollapseMinShells = 7;

	// Atmosphere & 6-District Rooftop Panorama
	int32 CrimsonMinShells = 5;
	int32 FogMinShells = 10;
	float CrimsonHoldS = 10.5f;
	float CrimsonDecayS = 14.0f;
	float FogHoldS = 8.5f;
	float FogDecayS = 38.0f;
	float FogPeakDensity = 0.036f;
	FLinearColor CrimsonSkyRGB = FLinearColor(1.48f, 0.24f, 0.17f, 1.0f);
	float PanoramaEnterHeightM = 14.5f;
	float PanoramaExitHeightM = 11.5f;
	float PanoramaViewDistScale = 1.45f;
	float PanoramaLodDistScale = 1.85f;
	bool bDynamicSunCycle = true;
	float SunPitchBaseDeg = -27.5f;
	float SunPitchAmpDeg = 4.2f;
	float SunYawBaseDeg = -128.0f;
	float SunDriftDegPerSec = 0.42f;
	float CloudWindSpeed = 1.0f;
	float LightShaftBloomScale = 0.26f;

	// Mothership PPO
	bool bBotEnabledOnStart = true;
	float MothershipMaxHP = 260.f;
	float MothershipSpawnDistM = 700.f;
	float MothershipStandoffRadiusM = 708.f;
	float MothershipRetreatRadiusM = 808.f;
	float MothershipPatrolRadiusM = 638.f;
	float MothershipTargetAglM = 142.f;
	float MothershipRespawnAAS = 15.f;
	float MothershipRespawnPlayerS = 18.f;
	float PpoSampleTemp = 0.35f;
	int32 FpvMaxAmmo = 12;
	float FpvReloadOneS = 4.2f;
	float FpvStealthReloadMul = 2.2f;
	float FpvMaxHP = 26.f;
	int32 PlayerHunterFpvCount = 3;
	float PlayerHunterReplenishS = 14.0f;
	float PlayerHunterFirstDispatchS = 8.0f;

	// Air Defense & Infantry Ballistics
	float FirstSpotRangeM = 680.f;
	float VisualLossRangeM = 770.f;
	float FpvSpotUncuedM = 320.f;
	float FpvSpotCuedAAM = 460.f;
	float FpvSpotCuedAKM = 290.f;
	float FlareDurationS = 22.0f;
	float FlareCooldownS = 11.5f;
	int32 Zu23Clip = 40;
	int32 VulcanClip = 60;
	int32 AASpareClips = 3;
	float AAReloadS = 3.60f;
	int32 AKMag = 30;
	int32 AKSpareMags = 3;
	float AKReloadS = 2.15f;
	float AAFpvDamage = 28.f;
	float AKFpvDamage = 26.f;

	// A-Life
	bool bNorthernDispersalOnStart = true;
	float HotZoneDurationS = 28.f;
	float HotZoneRadiusM = 32.f;
	float PickupRelocRadiusM = 42.f;
	float PatrolMinS = 16.f;
	float PatrolMaxS = 30.f;

	bool LoadFromDisk(FString& OutResolvedPath);
	static FString ResolveExternalOrBundledPath(const FString& FileName);
};

struct FP6BuildingDesc
{
	FString Key;
	FString TitleRu;
	FString Archetype;
	bool bIsResidential = false;
	int32 NumWings = 1;
	float YawDeg = 0.f;
	FVector ScaleXYZ = FVector(1.f, 1.f, 1.f);
	FVector CenterWorld = FVector::ZeroVector;
	FVector BoxMin = FVector::ZeroVector;
	FVector BoxMax = FVector::ZeroVector;
	float RoofZWorld = 1200.f;
};

struct FP6GarrisonUnit
{
	int32 Id = 0;
	FString Cls;
	FString LabelRu;
	FString BKey;
	FString Surface;
	FString MeshPath;
	FString TurretMeshPath;
	FString AnimPath;
	FVector SpawnLoc = FVector::ZeroVector;
	FVector BaseLoc = FVector::ZeroVector;
	FVector ScaleXYZ = FVector(1.f, 1.f, 1.f);
	FVector TurretOffset = FVector::ZeroVector;
	float YawDeg = 0.f;
	float HP = 100.f;
	float MaxHP = 100.f;
	float SuppressedUntil = -10.f;
	bool bAlive = true;
	bool bDucked = false;
	bool bCrippled = false;
	bool bIsSkeletal = false;
	FString CrewRole = TEXT("rifleman");
	int32 AssignedMountId = -1;
	FVector NorthSpawnLoc = FVector::ZeroVector;
	float NorthSpawnYaw = 0.f;
	FVector BldgEntryLoc = FVector::ZeroVector;
	FVector2D WindowNormal2D = FVector2D(1.f, 0.f);
	TWeakObjectPtr<AActor> BodyActor;
	TWeakObjectPtr<AActor> TurretActor;
};

struct FP6RoadSpot
{
	FVector Loc = FVector::ZeroVector;
	float YawDeg = 0.f;
};

struct FP6TacticalSlot
{
	FString Surface;
	FString BKey;
	FVector Loc = FVector::ZeroVector;
	float YawDeg = 0.f;
	FVector2D Normal2D = FVector2D(1.f, 0.f);
	bool bAirCover = false;
	FVector EntryLoc = FVector::ZeroVector;
	int32 OccupiedByUnitId = -1;
};

struct FP6OpticalBox
{
	FString Cls;
	FString LabelRu;
	float Conf = 0.f;
	FVector2D UVMin = FVector2D::ZeroVector;
	FVector2D UVMax = FVector2D::ZeroVector;
	FVector WorldLoc = FVector::ZeroVector;
	int32 UnitId = -1;
	bool bIsP6District = false;
	bool bIsTargetable = false;
	bool bIsPlayer = false;
	bool bAiSensorLocked = false;
	float DistM = 0.f;
};

struct FP6HunterPortal
{
	FString BKey;
	FVector OutsidePt = FVector::ZeroVector;
	FVector ThresholdPt = FVector::ZeroVector;
	FVector InsidePt = FVector::ZeroVector;
	FVector2D OutNormal2D = FVector2D(1.f, 0.f);
	bool bIsBreach = false;
};

struct FP6PlayerSightingRecord
{
	int32 Index = 0;
	float StartTimeS = 0.f;
	float EndTimeS = 0.f;
	float StartDistM = 0.f;
	bool bCrouched = false;
};

struct FP6SupplyCrate
{
	FVector Loc = FVector::ZeroVector;
	float YawDeg = 0.f;
	float Cooldown = 0.f;
	TWeakObjectPtr<AActor> Actor;
};

struct FP6PlayerSpawnSpot
{
	FString LabelRu;
	FVector Loc = FVector::ZeroVector;
	float YawDeg = 0.f;
};

struct FP6WarPlumeSpot
{
	FVector Loc = FVector::ZeroVector;
	bool bWithFire = false;
};

struct FP6PreseedCrater
{
	FVector Loc = FVector::ZeroVector;
	float DiameterCm = 700.f;
};

struct FP6KillFeedItem
{
	int32 Id = 0;
	FString AttackerRu;
	FString WeaponTag;
	FString BadgeRu;
	FString VictimRu;
	bool bFriendly = true;
	bool bIsHVT = false;
	float TimeLeft = 8.0f;
};

struct FP6SalvoCard
{
	int32 SalvoId = 0;
	int32 TotalShells = 0;
	int32 LandedShells = 0;
	int32 Kills = 0;
	int32 Damaged = 0;
	int32 Suppressed = 0;
	FString StageRu;
	float TimeLeft = 9.0f;
};

struct FP6ScenarioData
{
	FVector CityOffset = FVector::ZeroVector;
	TMap<FString, FP6BuildingDesc> Buildings;
	TArray<FP6GarrisonUnit> Units;
	TArray<FP6SupplyCrate> Crates;
	TArray<FP6PlayerSpawnSpot> Spawns;
	TArray<FP6WarPlumeSpot> WarPlumes;
	TArray<FP6PreseedCrater> PreseedCraters;
	TArray<FP6RoadSpot> PickupRoadSpots;
	TArray<FP6TacticalSlot> TacticalSlots;

	bool LoadScenarioFromDisk(FString& OutResolvedPath);
};
