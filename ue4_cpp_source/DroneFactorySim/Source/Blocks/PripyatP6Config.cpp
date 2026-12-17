#include "PripyatP6Types.h"

#include "Dom/JsonObject.h"
#include "Misc/FileHelper.h"
#include "Misc/Paths.h"
#include "Serialization/JsonReader.h"
#include "Serialization/JsonSerializer.h"

namespace
{
	static FVector ParseVec3(const TArray<TSharedPtr<FJsonValue>>* Arr, const FVector& Fallback)
	{
		if (!Arr || Arr->Num() < 3)
		{
			return Fallback;
		}
		return FVector(
			static_cast<float>((*Arr)[0]->AsNumber()),
			static_cast<float>((*Arr)[1]->AsNumber()),
			static_cast<float>((*Arr)[2]->AsNumber())
		);
	}
}

FString FP6NativeConfig::ResolveExternalOrBundledPath(const FString& FileName)
{
	TArray<FString> Candidates;
	Candidates.Add(FString(TEXT("C:/Users/123/Desktop/Наталья проф/configs/")) + FileName);
	Candidates.Add(FPaths::Combine(FPaths::ProjectDir(), TEXT("Configs/PripyatP6"), FileName));
	Candidates.Add(FPaths::Combine(FPaths::LaunchDir(), TEXT("configs"), FileName));
	Candidates.Add(FPaths::Combine(FPaths::LaunchDir(), TEXT("Blocks/Configs/PripyatP6"), FileName));
	Candidates.Add(FPaths::Combine(FPaths::LaunchDir(), TEXT("DroneFactorySim/Configs/PripyatP6"), FileName));
	Candidates.Add(FString(TEXT("c:/Users/123/Desktop/Наталья проф/pripyat_defense/weights/")) + FileName);

	for (const FString& Cand : Candidates)
	{
		if (FPaths::FileExists(Cand))
		{
			return Cand;
		}
	}
	return FString();
}

bool FP6NativeConfig::LoadFromDisk(FString& OutResolvedPath)
{
	OutResolvedPath = ResolveExternalOrBundledPath(TEXT("p6_native_config.json"));
	if (OutResolvedPath.IsEmpty())
	{
		return false;
	}

	FString RawJson;
	if (!FFileHelper::LoadFileToString(RawJson, *OutResolvedPath))
	{
		return false;
	}

	TSharedPtr<FJsonObject> Root;
	TSharedRef<TJsonReader<>> Reader = TJsonReaderFactory<>::Create(RawJson);
	if (!FJsonSerializer::Deserialize(Reader, Root) || !Root.IsValid())
	{
		return false;
	}

	const TArray<TSharedPtr<FJsonValue>>* CVarArr = nullptr;
	if (Root->TryGetArrayField(TEXT("render_cvars"), CVarArr) && CVarArr)
	{
		RenderCVars.Reset();
		for (const auto& Val : *CVarArr)
		{
			FString Str;
			if (Val.IsValid() && Val->TryGetString(Str) && !Str.IsEmpty())
			{
				RenderCVars.Add(Str);
			}
		}
	}

	const TSharedPtr<FJsonObject>* SolObj = nullptr;
	if (Root->TryGetObjectField(TEXT("soldier"), SolObj) && SolObj && SolObj->IsValid())
	{
		const auto& S = *SolObj;
		double V = 0.0;
		if (S->TryGetNumberField(TEXT("max_hp"), V)) MaxHP = static_cast<float>(V);
		if (S->TryGetNumberField(TEXT("max_armor"), V)) MaxArmor = static_cast<float>(V);
		if (S->TryGetNumberField(TEXT("medkits"), V)) StartMedkits = static_cast<int32>(V);
		if (S->TryGetNumberField(TEXT("mag_size"), V)) MagSize = static_cast<int32>(V);
		if (S->TryGetNumberField(TEXT("reserve_ammo"), V)) StartReserveAmmo = static_cast<int32>(V);
		if (S->TryGetNumberField(TEXT("max_reserve"), V)) MaxReserveAmmo = static_cast<int32>(V);
		if (S->TryGetNumberField(TEXT("grenades"), V)) StartGrenades = static_cast<int32>(V);
		if (S->TryGetNumberField(TEXT("fire_interval_s"), V)) FireIntervalS = static_cast<float>(V);
		if (S->TryGetNumberField(TEXT("ak_damage"), V)) AkDamage = static_cast<float>(V);
		if (S->TryGetNumberField(TEXT("gp25_damage"), V)) Gp25Damage = static_cast<float>(V);
		if (S->TryGetNumberField(TEXT("gp25_radius_cm"), V)) Gp25RadiusCm = static_cast<float>(V);
		if (S->TryGetNumberField(TEXT("walk_speed"), V)) WalkSpeed = static_cast<float>(V);
		if (S->TryGetNumberField(TEXT("sprint_speed"), V)) SprintSpeed = static_cast<float>(V);
		if (S->TryGetNumberField(TEXT("crouch_speed"), V)) CrouchSpeed = static_cast<float>(V);
		if (S->TryGetNumberField(TEXT("ads_speed"), V)) AdsSpeed = static_cast<float>(V);
		if (S->TryGetNumberField(TEXT("mouse_sens"), V)) MouseSens = static_cast<float>(V);
		if (S->TryGetNumberField(TEXT("ads_sens"), V)) AdsSens = static_cast<float>(V);
	}

	const TSharedPtr<FJsonObject>* ArtObj = nullptr;
	if (Root->TryGetObjectField(TEXT("artillery"), ArtObj) && ArtObj && ArtObj->IsValid())
	{
		const auto& A = *ArtObj;
		double V = 0.0;
		bool B = false;
		if (A->TryGetNumberField(TEXT("stage0_shells"), V)) Stage0Shells = static_cast<int32>(V);
		if (A->TryGetNumberField(TEXT("stage1_min_shells"), V)) Stage1MinShells = static_cast<int32>(V);
		if (A->TryGetNumberField(TEXT("stage1_max_shells"), V)) Stage1MaxShells = static_cast<int32>(V);
		if (A->TryGetNumberField(TEXT("stage2_min_shells"), V)) Stage2MinShells = static_cast<int32>(V);
		if (A->TryGetNumberField(TEXT("stage2_max_shells"), V)) Stage2MaxShells = static_cast<int32>(V);
		if (A->TryGetNumberField(TEXT("adjust_radius_m"), V)) AdjustRadiusM = static_cast<float>(V);
		if (A->TryGetNumberField(TEXT("adjust_window_s"), V)) AdjustWindowS = static_cast<float>(V);
		if (A->TryGetNumberField(TEXT("stage0_cooldown_s"), V)) Stage0CooldownS = static_cast<float>(V);
		if (A->TryGetNumberField(TEXT("full_cooldown_s"), V)) FullCooldownS = static_cast<float>(V);
		if (A->TryGetNumberField(TEXT("frag_radius_m"), V)) FragRadiusM = static_cast<float>(V);
		if (A->TryGetNumberField(TEXT("shake_max_radius_m"), V)) ShakeMaxRadiusM = static_cast<float>(V);
		if (A->TryGetBoolField(TEXT("auto_barrage_on_start"), B)) bAutoBarrageOnStart = B;
		if (A->TryGetNumberField(TEXT("auto_barrage_interval_s"), V)) AutoBarrageIntervalS = static_cast<float>(V);
		if (A->TryGetNumberField(TEXT("section_collapse_hit_ratio"), V)) SectionCollapseHitRatio = FMath::Clamp(static_cast<float>(V), 0.50f, 1.0f);
		if (A->TryGetNumberField(TEXT("rapid_collapse_min_shells"), V)) RapidCollapseMinShells = FMath::Max(3, static_cast<int32>(V));
	}

	const TSharedPtr<FJsonObject>* AtmObj = nullptr;
	if (Root->TryGetObjectField(TEXT("atmosphere"), AtmObj) && AtmObj && AtmObj->IsValid())
	{
		const auto& M = *AtmObj;
		double V = 0.0;
		bool B = true;
		if (M->TryGetNumberField(TEXT("crimson_min_shells"), V)) CrimsonMinShells = static_cast<int32>(V);
		if (M->TryGetNumberField(TEXT("fog_min_shells"), V)) FogMinShells = static_cast<int32>(V);
		if (M->TryGetNumberField(TEXT("crimson_hold_s"), V)) CrimsonHoldS = static_cast<float>(V);
		if (M->TryGetNumberField(TEXT("crimson_decay_s"), V)) CrimsonDecayS = static_cast<float>(V);
		if (M->TryGetNumberField(TEXT("fog_hold_s"), V)) FogHoldS = static_cast<float>(V);
		if (M->TryGetNumberField(TEXT("fog_decay_s"), V)) FogDecayS = static_cast<float>(V);
		if (M->TryGetNumberField(TEXT("fog_peak_density"), V)) FogPeakDensity = static_cast<float>(V);
		if (M->TryGetNumberField(TEXT("panorama_enter_height_m"), V)) PanoramaEnterHeightM = static_cast<float>(V);
		if (M->TryGetNumberField(TEXT("panorama_exit_height_m"), V)) PanoramaExitHeightM = static_cast<float>(V);
		if (M->TryGetNumberField(TEXT("panorama_view_dist_scale"), V)) PanoramaViewDistScale = FMath::Clamp(static_cast<float>(V), 0.7f, 2.5f);
		if (M->TryGetNumberField(TEXT("panorama_lod_dist_scale"), V)) PanoramaLodDistScale = FMath::Clamp(static_cast<float>(V), 0.6f, 3.0f);
		if (M->TryGetBoolField(TEXT("dynamic_sun_cycle"), B)) bDynamicSunCycle = B;
		if (M->TryGetNumberField(TEXT("sun_pitch_base_deg"), V)) SunPitchBaseDeg = FMath::Clamp(static_cast<float>(V), -65.f, -8.f);
		if (M->TryGetNumberField(TEXT("sun_pitch_amp_deg"), V)) SunPitchAmpDeg = FMath::Clamp(static_cast<float>(V), 0.f, 18.f);
		if (M->TryGetNumberField(TEXT("sun_yaw_base_deg"), V)) SunYawBaseDeg = static_cast<float>(V);
		if (M->TryGetNumberField(TEXT("sun_drift_deg_per_sec"), V)) SunDriftDegPerSec = FMath::Clamp(static_cast<float>(V), -3.f, 3.f);
		if (M->TryGetNumberField(TEXT("cloud_wind_speed"), V)) CloudWindSpeed = FMath::Clamp(static_cast<float>(V), 0.f, 4.f);
		if (M->TryGetNumberField(TEXT("light_shaft_bloom_scale"), V)) LightShaftBloomScale = FMath::Clamp(static_cast<float>(V), 0.f, 1.0f);
		const TArray<TSharedPtr<FJsonValue>>* RgbArr = nullptr;
		if (M->TryGetArrayField(TEXT("crimson_sky_rgb"), RgbArr) && RgbArr && RgbArr->Num() >= 3)
		{
			CrimsonSkyRGB = FLinearColor(
				static_cast<float>((*RgbArr)[0]->AsNumber()),
				static_cast<float>((*RgbArr)[1]->AsNumber()),
				static_cast<float>((*RgbArr)[2]->AsNumber()),
				1.0f
			);
		}
	}

	const TSharedPtr<FJsonObject>* PpoObj = nullptr;
	if (Root->TryGetObjectField(TEXT("mothership_ppo"), PpoObj) && PpoObj && PpoObj->IsValid())
	{
		const auto& P = *PpoObj;
		double V = 0.0;
		bool B = true;
		if (P->TryGetBoolField(TEXT("bot_enabled_on_start"), B)) bBotEnabledOnStart = B;
		if (P->TryGetNumberField(TEXT("max_hp"), V)) MothershipMaxHP = static_cast<float>(V);
		if (P->TryGetNumberField(TEXT("spawn_dist_m"), V)) MothershipSpawnDistM = static_cast<float>(V);
		if (P->TryGetNumberField(TEXT("standoff_radius_m"), V)) MothershipStandoffRadiusM = static_cast<float>(V);
		if (P->TryGetNumberField(TEXT("retreat_radius_m"), V)) MothershipRetreatRadiusM = static_cast<float>(V);
		if (P->TryGetNumberField(TEXT("patrol_radius_m"), V)) MothershipPatrolRadiusM = static_cast<float>(V);
		if (P->TryGetNumberField(TEXT("target_agl_m"), V)) MothershipTargetAglM = static_cast<float>(V);
		if (P->TryGetNumberField(TEXT("respawn_aa_s"), V)) MothershipRespawnAAS = static_cast<float>(V);
		if (P->TryGetNumberField(TEXT("respawn_player_s"), V)) MothershipRespawnPlayerS = static_cast<float>(V);
		if (P->TryGetNumberField(TEXT("sample_temp"), V)) PpoSampleTemp = static_cast<float>(V);
		if (P->TryGetNumberField(TEXT("fpv_max_ammo"), V)) FpvMaxAmmo = static_cast<int32>(V);
		if (P->TryGetNumberField(TEXT("fpv_reload_one_s"), V)) FpvReloadOneS = static_cast<float>(V);
		if (P->TryGetNumberField(TEXT("fpv_stealth_reload_mul"), V)) FpvStealthReloadMul = static_cast<float>(V);
		if (P->TryGetNumberField(TEXT("fpv_max_hp"), V)) FpvMaxHP = static_cast<float>(V);
		if (P->TryGetNumberField(TEXT("player_hunter_fpv_count"), V)) PlayerHunterFpvCount = FMath::Clamp(static_cast<int32>(V), 0, 6);
		if (P->TryGetNumberField(TEXT("player_hunter_replenish_s"), V)) PlayerHunterReplenishS = FMath::Max(2.0f, static_cast<float>(V));
		if (P->TryGetNumberField(TEXT("player_hunter_first_dispatch_s"), V)) PlayerHunterFirstDispatchS = FMath::Max(1.0f, static_cast<float>(V));
	}

	const TSharedPtr<FJsonObject>* AdObj = nullptr;
	if (Root->TryGetObjectField(TEXT("air_defense"), AdObj) && AdObj && AdObj->IsValid())
	{
		const auto& D = *AdObj;
		double V = 0.0;
		if (D->TryGetNumberField(TEXT("first_spot_range_m"), V)) FirstSpotRangeM = static_cast<float>(V);
		if (D->TryGetNumberField(TEXT("visual_loss_range_m"), V)) VisualLossRangeM = static_cast<float>(V);
		if (D->TryGetNumberField(TEXT("fpv_spot_uncued_m"), V)) FpvSpotUncuedM = static_cast<float>(V);
		if (D->TryGetNumberField(TEXT("fpv_spot_cued_aa_m"), V)) FpvSpotCuedAAM = static_cast<float>(V);
		if (D->TryGetNumberField(TEXT("fpv_spot_cued_ak_m"), V)) FpvSpotCuedAKM = static_cast<float>(V);
		if (D->TryGetNumberField(TEXT("flare_duration_s"), V)) FlareDurationS = static_cast<float>(V);
		if (D->TryGetNumberField(TEXT("flare_cooldown_s"), V)) FlareCooldownS = static_cast<float>(V);
		if (D->TryGetNumberField(TEXT("zu23_clip"), V)) Zu23Clip = static_cast<int32>(V);
		if (D->TryGetNumberField(TEXT("vulcan_clip"), V)) VulcanClip = static_cast<int32>(V);
		if (D->TryGetNumberField(TEXT("aa_spare_clips"), V)) AASpareClips = static_cast<int32>(V);
		if (D->TryGetNumberField(TEXT("aa_reload_s"), V)) AAReloadS = static_cast<float>(V);
		if (D->TryGetNumberField(TEXT("ak_mag"), V)) AKMag = static_cast<int32>(V);
		if (D->TryGetNumberField(TEXT("ak_spare_mags"), V)) AKSpareMags = static_cast<int32>(V);
		if (D->TryGetNumberField(TEXT("ak_reload_s"), V)) AKReloadS = static_cast<float>(V);
		if (D->TryGetNumberField(TEXT("aa_fpv_damage"), V)) AAFpvDamage = static_cast<float>(V);
		if (D->TryGetNumberField(TEXT("ak_fpv_damage"), V)) AKFpvDamage = static_cast<float>(V);
	}

	const TSharedPtr<FJsonObject>* AlObj = nullptr;
	if (Root->TryGetObjectField(TEXT("alife"), AlObj) && AlObj && AlObj->IsValid())
	{
		const auto& L = *AlObj;
		double V = 0.0;
		bool B = true;
		if (L->TryGetBoolField(TEXT("northern_dispersal_on_start"), B)) bNorthernDispersalOnStart = B;
		if (L->TryGetNumberField(TEXT("hot_zone_duration_s"), V)) HotZoneDurationS = static_cast<float>(V);
		if (L->TryGetNumberField(TEXT("hot_zone_radius_m"), V)) HotZoneRadiusM = static_cast<float>(V);
		if (L->TryGetNumberField(TEXT("pickup_reloc_radius_m"), V)) PickupRelocRadiusM = static_cast<float>(V);
		if (L->TryGetNumberField(TEXT("patrol_min_s"), V)) PatrolMinS = static_cast<float>(V);
		if (L->TryGetNumberField(TEXT("patrol_max_s"), V)) PatrolMaxS = static_cast<float>(V);
	}

	return true;
}

bool FP6ScenarioData::LoadScenarioFromDisk(FString& OutResolvedPath)
{
	OutResolvedPath = FP6NativeConfig::ResolveExternalOrBundledPath(TEXT("p6_garrison_and_buildings.json"));
	if (OutResolvedPath.IsEmpty())
	{
		return false;
	}

	FString RawJson;
	if (!FFileHelper::LoadFileToString(RawJson, *OutResolvedPath))
	{
		return false;
	}

	TSharedPtr<FJsonObject> Root;
	TSharedRef<TJsonReader<>> Reader = TJsonReaderFactory<>::Create(RawJson);
	if (!FJsonSerializer::Deserialize(Reader, Root) || !Root.IsValid())
	{
		return false;
	}

	Buildings.Reset();
	Units.Reset();
	Crates.Reset();
	Spawns.Reset();
	WarPlumes.Reset();
	PreseedCraters.Reset();
	PickupRoadSpots.Reset();
	TacticalSlots.Reset();

	const TArray<TSharedPtr<FJsonValue>>* ArrPtr = nullptr;
	if (Root->TryGetArrayField(TEXT("city_offset"), ArrPtr))
	{
		CityOffset = ParseVec3(ArrPtr, FVector::ZeroVector);
	}

	if (Root->TryGetArrayField(TEXT("buildings"), ArrPtr) && ArrPtr)
	{
		for (const auto& Val : *ArrPtr)
		{
			const TSharedPtr<FJsonObject>* BObj = nullptr;
			if (!Val.IsValid() || !Val->TryGetObject(BObj) || !BObj || !BObj->IsValid())
			{
				continue;
			}
			const auto& B = *BObj;
			FP6BuildingDesc D;
			B->TryGetStringField(TEXT("key"), D.Key);
			B->TryGetStringField(TEXT("title_ru"), D.TitleRu);
			B->TryGetStringField(TEXT("archetype"), D.Archetype);
			B->TryGetBoolField(TEXT("is_residential"), D.bIsResidential);
			double Num = 0.0;
			if (B->TryGetNumberField(TEXT("num_wings"), Num)) D.NumWings = static_cast<int32>(Num);
			if (B->TryGetNumberField(TEXT("yaw_deg"), Num)) D.YawDeg = static_cast<float>(Num);
			if (B->TryGetNumberField(TEXT("roof_z_world"), Num)) D.RoofZWorld = static_cast<float>(Num);

			const TArray<TSharedPtr<FJsonValue>>* VArr = nullptr;
			if (B->TryGetArrayField(TEXT("scale_xyz"), VArr)) D.ScaleXYZ = ParseVec3(VArr, FVector(1.f, 1.f, 1.f));
			if (B->TryGetArrayField(TEXT("center_world"), VArr)) D.CenterWorld = ParseVec3(VArr, FVector::ZeroVector);
			if (B->TryGetArrayField(TEXT("box_min"), VArr)) D.BoxMin = ParseVec3(VArr, FVector::ZeroVector);
			if (B->TryGetArrayField(TEXT("box_max"), VArr)) D.BoxMax = ParseVec3(VArr, FVector::ZeroVector);
			if (!D.Key.IsEmpty())
			{
				Buildings.Add(D.Key, D);
			}
		}
	}

	if (Root->TryGetArrayField(TEXT("units"), ArrPtr) && ArrPtr)
	{
		for (const auto& Val : *ArrPtr)
		{
			const TSharedPtr<FJsonObject>* UObj = nullptr;
			if (!Val.IsValid() || !Val->TryGetObject(UObj) || !UObj || !UObj->IsValid())
			{
				continue;
			}
			const auto& U = *UObj;
			FP6GarrisonUnit Item;
			double Num = 0.0;
			if (U->TryGetNumberField(TEXT("id"), Num)) Item.Id = static_cast<int32>(Num);
			U->TryGetStringField(TEXT("cls"), Item.Cls);
			U->TryGetStringField(TEXT("label_ru"), Item.LabelRu);
			U->TryGetStringField(TEXT("bkey"), Item.BKey);
			U->TryGetStringField(TEXT("surface"), Item.Surface);
			U->TryGetStringField(TEXT("mesh_path"), Item.MeshPath);
			U->TryGetStringField(TEXT("turret_mesh_path"), Item.TurretMeshPath);
			U->TryGetStringField(TEXT("anim_path"), Item.AnimPath);
			if (U->TryGetNumberField(TEXT("yaw_deg"), Num)) Item.YawDeg = static_cast<float>(Num);
			if (U->TryGetNumberField(TEXT("hp"), Num)) Item.HP = static_cast<float>(Num);
			if (U->TryGetNumberField(TEXT("max_hp"), Num)) Item.MaxHP = static_cast<float>(Num);
			U->TryGetBoolField(TEXT("is_skeletal"), Item.bIsSkeletal);

			const TArray<TSharedPtr<FJsonValue>>* VArr = nullptr;
			if (U->TryGetArrayField(TEXT("xyz"), VArr))
			{
				Item.SpawnLoc = ParseVec3(VArr, FVector::ZeroVector);
				Item.BaseLoc = Item.SpawnLoc;
			}
			if (U->TryGetArrayField(TEXT("scale_xyz"), VArr)) Item.ScaleXYZ = ParseVec3(VArr, FVector(1.f, 1.f, 1.f));
			if (U->TryGetArrayField(TEXT("turret_offset"), VArr)) Item.TurretOffset = ParseVec3(VArr, FVector::ZeroVector);
			U->TryGetStringField(TEXT("crew_role"), Item.CrewRole);
			if (U->TryGetNumberField(TEXT("assigned_mount_id"), Num)) Item.AssignedMountId = static_cast<int32>(Num);
			if (U->TryGetArrayField(TEXT("north_spawn_xyz"), VArr)) Item.NorthSpawnLoc = ParseVec3(VArr, Item.SpawnLoc);
			else Item.NorthSpawnLoc = Item.SpawnLoc;
			if (U->TryGetNumberField(TEXT("north_spawn_yaw"), Num)) Item.NorthSpawnYaw = static_cast<float>(Num);
			else Item.NorthSpawnYaw = Item.YawDeg;
			if (U->TryGetArrayField(TEXT("bldg_entry_xyz"), VArr)) Item.BldgEntryLoc = ParseVec3(VArr, Item.SpawnLoc);
			else Item.BldgEntryLoc = Item.SpawnLoc;
			if (U->TryGetArrayField(TEXT("window_normal"), VArr) && VArr && VArr->Num() >= 2)
			{
				Item.WindowNormal2D = FVector2D(static_cast<float>((*VArr)[0]->AsNumber()), static_cast<float>((*VArr)[1]->AsNumber())).GetSafeNormal();
				if (Item.WindowNormal2D.IsNearlyZero()) Item.WindowNormal2D = FVector2D(1.f, 0.f);
			}
			Units.Add(Item);
		}
	}

	if (Root->TryGetArrayField(TEXT("crates"), ArrPtr) && ArrPtr)
	{
		for (const auto& Val : *ArrPtr)
		{
			const TSharedPtr<FJsonObject>* CObj = nullptr;
			if (!Val.IsValid() || !Val->TryGetObject(CObj) || !CObj || !CObj->IsValid())
			{
				continue;
			}
			FP6SupplyCrate C;
			const TArray<TSharedPtr<FJsonValue>>* VArr = nullptr;
			if ((*CObj)->TryGetArrayField(TEXT("xyz"), VArr)) C.Loc = ParseVec3(VArr, FVector::ZeroVector);
			double Num = 0.0;
			if ((*CObj)->TryGetNumberField(TEXT("yaw_deg"), Num)) C.YawDeg = static_cast<float>(Num);
			Crates.Add(C);
		}
	}

	if (Root->TryGetArrayField(TEXT("player_spawns"), ArrPtr) && ArrPtr)
	{
		for (const auto& Val : *ArrPtr)
		{
			const TSharedPtr<FJsonObject>* SObj = nullptr;
			if (!Val.IsValid() || !Val->TryGetObject(SObj) || !SObj || !SObj->IsValid())
			{
				continue;
			}
			FP6PlayerSpawnSpot Sp;
			(*SObj)->TryGetStringField(TEXT("label_ru"), Sp.LabelRu);
			const TArray<TSharedPtr<FJsonValue>>* VArr = nullptr;
			if ((*SObj)->TryGetArrayField(TEXT("xyz"), VArr)) Sp.Loc = ParseVec3(VArr, FVector::ZeroVector);
			double Num = 0.0;
			if ((*SObj)->TryGetNumberField(TEXT("yaw_deg"), Num)) Sp.YawDeg = static_cast<float>(Num);
			Spawns.Add(Sp);
		}
	}

	if (Root->TryGetArrayField(TEXT("war_plumes"), ArrPtr) && ArrPtr)
	{
		for (const auto& Val : *ArrPtr)
		{
			const TSharedPtr<FJsonObject>* WObj = nullptr;
			if (!Val.IsValid() || !Val->TryGetObject(WObj) || !WObj || !WObj->IsValid())
			{
				continue;
			}
			FP6WarPlumeSpot Wp;
			const TArray<TSharedPtr<FJsonValue>>* VArr = nullptr;
			if ((*WObj)->TryGetArrayField(TEXT("xyz"), VArr)) Wp.Loc = ParseVec3(VArr, FVector::ZeroVector);
			(*WObj)->TryGetBoolField(TEXT("with_fire"), Wp.bWithFire);
			WarPlumes.Add(Wp);
		}
	}

	if (Root->TryGetArrayField(TEXT("preseed_craters"), ArrPtr) && ArrPtr)
	{
		for (const auto& Val : *ArrPtr)
		{
			const TSharedPtr<FJsonObject>* PObj = nullptr;
			if (!Val.IsValid() || !Val->TryGetObject(PObj) || !PObj || !PObj->IsValid())
			{
				continue;
			}
			FP6PreseedCrater Pc;
			const TArray<TSharedPtr<FJsonValue>>* VArr = nullptr;
			if ((*PObj)->TryGetArrayField(TEXT("xyz"), VArr)) Pc.Loc = ParseVec3(VArr, FVector::ZeroVector);
			double Num = 700.0;
			if ((*PObj)->TryGetNumberField(TEXT("diameter_cm"), Num)) Pc.DiameterCm = static_cast<float>(Num);
			PreseedCraters.Add(Pc);
		}
	}

	if (Root->TryGetArrayField(TEXT("pickup_road_spots"), ArrPtr) && ArrPtr)
	{
		for (const auto& Val : *ArrPtr)
		{
			const TSharedPtr<FJsonObject>* RObj = nullptr;
			if (!Val.IsValid() || !Val->TryGetObject(RObj) || !RObj || !RObj->IsValid()) continue;
			FP6RoadSpot R;
			const TArray<TSharedPtr<FJsonValue>>* VArr = nullptr;
			if ((*RObj)->TryGetArrayField(TEXT("xyz"), VArr)) R.Loc = ParseVec3(VArr, FVector::ZeroVector);
			double Num = 0.0;
			if ((*RObj)->TryGetNumberField(TEXT("yaw_deg"), Num)) R.YawDeg = static_cast<float>(Num);
			PickupRoadSpots.Add(R);
		}
	}

	if (Root->TryGetArrayField(TEXT("tactical_slots"), ArrPtr) && ArrPtr)
	{
		for (const auto& Val : *ArrPtr)
		{
			const TSharedPtr<FJsonObject>* TObj = nullptr;
			if (!Val.IsValid() || !Val->TryGetObject(TObj) || !TObj || !TObj->IsValid()) continue;
			FP6TacticalSlot T;
			(*TObj)->TryGetStringField(TEXT("surface"), T.Surface);
			(*TObj)->TryGetStringField(TEXT("bkey"), T.BKey);
			const TArray<TSharedPtr<FJsonValue>>* VArr = nullptr;
			if ((*TObj)->TryGetArrayField(TEXT("xyz"), VArr)) T.Loc = ParseVec3(VArr, FVector::ZeroVector);
			if ((*TObj)->TryGetArrayField(TEXT("entry_xyz"), VArr)) T.EntryLoc = ParseVec3(VArr, T.Loc);
			else T.EntryLoc = T.Loc;
			double Num = 0.0;
			if ((*TObj)->TryGetNumberField(TEXT("yaw_deg"), Num)) T.YawDeg = static_cast<float>(Num);
			double Nx = 1.0, Ny = 0.0;
			if ((*TObj)->TryGetNumberField(TEXT("nx"), Nx) && (*TObj)->TryGetNumberField(TEXT("ny"), Ny))
			{
				T.Normal2D = FVector2D(static_cast<float>(Nx), static_cast<float>(Ny)).GetSafeNormal();
				if (T.Normal2D.IsNearlyZero()) T.Normal2D = FVector2D(1.f, 0.f);
			}
			(*TObj)->TryGetBoolField(TEXT("air_cover"), T.bAirCover);
			TacticalSlots.Add(T);
		}
	}

	return Units.Num() > 0 && Buildings.Num() > 0;
}
