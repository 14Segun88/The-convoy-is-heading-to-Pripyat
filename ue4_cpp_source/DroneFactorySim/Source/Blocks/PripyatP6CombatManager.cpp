#include "PripyatP6CombatManager.h"
#include "PripyatSoldierAnimInstance.h"
#include "PripyatSoldierPawn.h"

#include "Components/AudioComponent.h"
#include "Components/DecalComponent.h"
#include "Components/DirectionalLightComponent.h"
#include "Components/ExponentialHeightFogComponent.h"
#include "Components/HierarchicalInstancedStaticMeshComponent.h"
#include "Components/PointLightComponent.h"
#include "Components/SkeletalMeshComponent.h"
#include "Components/SkyLightComponent.h"
#include "Components/StaticMeshComponent.h"
#include "Engine/DecalActor.h"
#include "Engine/Engine.h"
#include "Engine/DirectionalLight.h"
#include "Engine/ExponentialHeightFog.h"
#include "Engine/GameViewportClient.h"
#include "Engine/PointLight.h"
#include "Engine/PostProcessVolume.h"
#include "Engine/SkyLight.h"
#include "Engine/StaticMesh.h"
#include "Engine/StaticMeshActor.h"
#include "Engine/Texture2D.h"
#include "Engine/TextureCube.h"
#include "EngineUtils.h"
#include "Animation/AnimSequence.h"
#include "Animation/SkeletalMeshActor.h"
#include "GenericPlatform/GenericPlatformMisc.h"
#include "HAL/FileManager.h"
#include "HAL/PlatformFilemanager.h"
#include "ImageUtils.h"
#include "Kismet/GameplayStatics.h"
#include "Kismet/KismetMaterialLibrary.h"
#include "Materials/Material.h"
#include "Materials/MaterialExpression.h"
#include "Materials/MaterialInstance.h"
#include "Materials/MaterialInstanceDynamic.h"
#include "Materials/MaterialInterface.h"
#include "Materials/MaterialParameterCollection.h"
#include "Misc/CommandLine.h"
#include "Misc/DateTime.h"
#include "Misc/FileHelper.h"
#include "Misc/Paths.h"
#include "Particles/Emitter.h"
#include "Particles/ParticleSystem.h"
#include "Particles/ParticleSystemComponent.h"
#include "Sound/SoundAttenuation.h"
#include "Sound/SoundBase.h"
#include "StaticMeshResources.h"
#include "UnrealClient.h"

static bool GbPripyatAudioShuttingDown = false;
static float GfPripyatDeferredExitTimer = -1.f;

extern CORE_API uint32 GGameThreadId;

namespace
{
	static float RandRange(float A, float B)
	{
		return FMath::FRandRange(A, B);
	}

	static float RandGauss(float Mean, float StdDev)
	{
		const float U1 = FMath::Max(1e-5f, FMath::FRand());
		const float U2 = FMath::FRand();
		const float Z = FMath::Sqrt(-2.f * FMath::Loge(U1)) * FMath::Cos(2.f * PI * U2);
		return Mean + StdDev * Z;
	}

	static FRotator FaceCamRot(const FVector& ObjLoc, const FVector& CamLoc, float RollDeg)
	{
		FVector Dir = CamLoc - ObjLoc;
		if (Dir.SizeSquared() < 1.f)
		{
			return FRotator::ZeroRotator;
		}
		FRotator R = Dir.Rotation();
		R.Roll = RollDeg;
		return R;
	}

	static bool ExtractBuildingTagInfo(AActor* Actor, FString& OutBKey, FString& OutTier, int32& OutWing)
	{
		OutBKey.Reset();
		OutTier.Reset();
		OutWing = 1;
		if (!Actor)
		{
			return false;
		}
		for (const FName& T : Actor->Tags)
		{
			const FString S = T.ToString();
			if (S.StartsWith(TEXT("BKEY_")))
			{
				OutBKey = S.Mid(5);
			}
			else if (S.StartsWith(TEXT("TIER_")))
			{
				OutTier = S.Mid(5);
			}
			else if (S.StartsWith(TEXT("WING_")))
			{
				OutWing = FCString::Atoi(*S.Mid(5));
			}
		}
		return !OutBKey.IsEmpty();
	}

	static FString CompassRu(float DxM, float DyM)
	{
		const float Deg = FMath::RadiansToDegrees(FMath::Atan2(DyM, DxM));
		if (Deg >= -22.5f && Deg < 22.5f) return TEXT("В");
		if (Deg >= 22.5f && Deg < 67.5f) return TEXT("ЮВ");
		if (Deg >= 67.5f && Deg < 112.5f) return TEXT("Ю");
		if (Deg >= 112.5f && Deg < 157.5f) return TEXT("ЮЗ");
		if (Deg >= 157.5f || Deg < -157.5f) return TEXT("З");
		if (Deg >= -157.5f && Deg < -112.5f) return TEXT("СЗ");
		if (Deg >= -112.5f && Deg < -67.5f) return TEXT("С");
		return TEXT("СВ");
	}
}

APripyatOvergrowthActor::APripyatOvergrowthActor()
{
	PrimaryActorTick.bCanEverTick = false;
	Tags.Add(TEXT("Tag_DeadCityOvergrowth"));

	SceneRoot = CreateDefaultSubobject<USceneComponent>(TEXT("SceneRoot"));
	SceneRoot->SetMobility(EComponentMobility::Movable);
	RootComponent = SceneRoot;

	auto MakeHISM = [&](const TCHAR* Name, int32 StartCull, int32 EndCull) -> UHierarchicalInstancedStaticMeshComponent*
	{
		UHierarchicalInstancedStaticMeshComponent* C = CreateDefaultSubobject<UHierarchicalInstancedStaticMeshComponent>(Name);
		C->SetupAttachment(SceneRoot);
		C->SetMobility(EComponentMobility::Movable);
		C->SetCollisionEnabled(ECollisionEnabled::NoCollision);
		C->SetGenerateOverlapEvents(false);
		C->SetCastShadow(false);
		C->bCastDynamicShadow = false;
		C->bEnableDensityScaling = false;
		C->SetCullDistances(StartCull, EndCull);
		return C;
	};

	BirchHISM = MakeHISM(TEXT("BirchHISM"), 52000, 68000);
	PineHISM = MakeHISM(TEXT("PineHISM"), 52000, 68000);
	ShrubSpringHISM = MakeHISM(TEXT("ShrubSpringHISM"), 28000, 42000);
	ShrubOchreHISM = MakeHISM(TEXT("ShrubOchreHISM"), 28000, 42000);
	GrassHISM = MakeHISM(TEXT("GrassHISM"), 11500, 17500);
}

void APripyatOvergrowthActor::EnableMaterialInstancedUsage(UMaterial* Mat)
{
	if (!Mat) return;
	Mat->bUsedWithInstancedStaticMeshes = true;
	bool bNeedsRecompile = false;
	Mat->SetMaterialUsage(bNeedsRecompile, MATUSAGE_InstancedStaticMeshes);
}

void APripyatOvergrowthActor::ConnectMaterialWPO(UMaterial* Mat, UMaterialExpression* Expr)
{
	EnableMaterialInstancedUsage(Mat);
#if WITH_EDITORONLY_DATA
	if (Mat && Expr)
	{
		Mat->WorldPositionOffset.Connect(0, Expr);
	}
#endif
}

APripyatP6CombatManager::APripyatP6CombatManager()
{
	PrimaryActorTick.bCanEverTick = true;
	PrimaryActorTick.bStartWithTickEnabled = true;

	USceneComponent* Root = CreateDefaultSubobject<USceneComponent>(TEXT("CombatMgrRoot"));
	Root->SetMobility(EComponentMobility::Movable);
	RootComponent = Root;
}

void APripyatP6CombatManager::BeginPlay()
{
	Super::BeginPlay();

	GbPripyatAudioShuttingDown = false;
	GfPripyatDeferredExitTimer = -1.f;

	bFullAutoVerifyMode = FParse::Param(FCommandLine::Get(), TEXT("P6FullAutoVerify"));
	bCaptureMothershipPlayerMode = FParse::Param(FCommandLine::Get(), TEXT("P6CaptureMothershipPlayerView"));
	bTestPlayerHuntMode = FParse::Param(FCommandLine::Get(), TEXT("P6TestPlayerHuntAndSightings"));
	bTestHunterPpo80Mode = FParse::Param(FCommandLine::Get(), TEXT("P6TestHunterPPO80"));
	bDatasetCaptureSelfTest = FParse::Param(FCommandLine::Get(), TEXT("P6DatasetCaptureSelfTest"));
	bDatasetCaptureMode = bDatasetCaptureSelfTest || FParse::Param(FCommandLine::Get(), TEXT("P6DatasetCapture"));
	FParse::Value(FCommandLine::Get(), TEXT("DatasetOut="), DatasetOutDir);
	bAutoVerifyMode = bFullAutoVerifyMode || FParse::Param(FCommandLine::Get(), TEXT("P6AutoVerify"));

	FString CfgPath, ScenPath;
	Config.LoadFromDisk(CfgPath);
	Scenario.LoadScenarioFromDisk(ScenPath);
	bAutoBarrage = Config.bAutoBarrageOnStart;
	NextAutoBarrageT = Config.AutoBarrageIntervalS;

	ApplyRenderCVars();
	DiscoverSceneActors();
	BakeGroundGrid();
	BuildWideBuildingSections();

	// Snap all ground units, building entries, northern staging spots, and tactical ground slots to baked ground Z
	for (FP6GarrisonUnit& U : Scenario.Units)
	{
		U.BldgEntryLoc.Z = FastGroundZ(U.BldgEntryLoc.X, U.BldgEntryLoc.Y);
		U.NorthSpawnLoc.Z = FastGroundZ(U.NorthSpawnLoc.X, U.NorthSpawnLoc.Y);
		if (U.Surface == TEXT("ground") && U.CrewRole != TEXT("pickup_gunner"))
		{
			const float Gz = FastGroundZ(U.SpawnLoc.X, U.SpawnLoc.Y);
			U.SpawnLoc.Z = Gz;
			U.BaseLoc.Z = Gz;
		}
	}
	for (FP6GarrisonUnit& U : Scenario.Units)
	{
		if (U.Surface == TEXT("ground") && U.CrewRole == TEXT("pickup_gunner") && Scenario.Units.IsValidIndex(U.AssignedMountId))
		{
			const float PickupZ = Scenario.Units[U.AssignedMountId].SpawnLoc.Z + 45.34f;
			U.SpawnLoc.Z = PickupZ;
			U.BaseLoc.Z = PickupZ;
		}
	}
	for (FP6RoadSpot& R : Scenario.PickupRoadSpots)
	{
		R.Loc.Z = FastGroundZ(R.Loc.X, R.Loc.Y);
	}
	for (FP6TacticalSlot& T : Scenario.TacticalSlots)
	{
		T.EntryLoc.Z = FastGroundZ(T.EntryLoc.X, T.EntryLoc.Y);
		if (T.Surface == TEXT("ground"))
		{
			T.Loc.Z = FastGroundZ(T.Loc.X, T.Loc.Y);
		}
	}

	LoadAssetsAndAudio();
	SpawnPools();
	SpawnGarrisonAndCrates();
	InfantrySys.Init(this);
	AirDefenseSys.Init(this);
	FpvSys.Init(this);
	MothershipSys.Init(this);
	UpdateVisualPanoramaMode(true);

	// Pre-seed craters + ambient war smoke
	for (const FP6PreseedCrater& Pc : Scenario.PreseedCraters)
	{
		const float Gz = FastGroundZ(Pc.Loc.X, Pc.Loc.Y);
		SpawnGroundCrater(FVector(Pc.Loc.X, Pc.Loc.Y, Gz - 2.f), FVector(0.f, 0.f, 1.f), Pc.DiameterCm);
	}
	UParticleSystem* PsSmoke = LoadObject<UParticleSystem>(nullptr, TEXT("/Game/StarterContent/Particles/P_Smoke.P_Smoke"));
	UParticleSystem* PsFire = LoadObject<UParticleSystem>(nullptr, TEXT("/Game/StarterContent/Particles/P_Fire.P_Fire"));
	if (PsSmoke)
	{
		for (const FP6WarPlumeSpot& Wp : Scenario.WarPlumes)
		{
			const float Gz = FastGroundZ(Wp.Loc.X, Wp.Loc.Y) + 12.f;
			FActorSpawnParameters Sp;
			Sp.SpawnCollisionHandlingOverride = ESpawnActorCollisionHandlingMethod::AlwaysSpawn;
			if (AEmitter* Em = GetWorld()->SpawnActor<AEmitter>(FVector(Wp.Loc.X, Wp.Loc.Y, Gz), FRotator::ZeroRotator, Sp))
			{
				Em->SetActorScale3D(FVector(1.1f, 1.1f, 1.25f));
				if (UParticleSystemComponent* Psc = Em->GetParticleSystemComponent())
				{
					Psc->SetTemplate(PsSmoke);
					Psc->SetCastShadow(false);
					Psc->SetCullDistance(32000.f);
					Psc->Activate(true);
				}
			}
			if (Wp.bWithFire && PsFire)
			{
				if (AEmitter* EmF = GetWorld()->SpawnActor<AEmitter>(FVector(Wp.Loc.X, Wp.Loc.Y, Gz), FRotator::ZeroRotator, Sp))
				{
					EmF->SetActorScale3D(FVector(0.55f, 0.55f, 0.55f));
					if (UParticleSystemComponent* PscF = EmF->GetParticleSystemComponent())
					{
						PscF->SetTemplate(PsFire);
						PscF->SetCastShadow(false);
						PscF->SetCullDistance(20000.f);
						PscF->Activate(true);
					}
				}
			}
		}
	}

	if (USoundBase* AmbSnd = Sounds.FindRef(TEXT("war_city_ambience_loop")))
	{
		if (IsValid(AmbSnd))
		{
			AmbienceComp = UGameplayStatics::SpawnSound2D(this, AmbSnd, 0.22f, 1.0f, 0.f, nullptr, false, false);
		}
	}

	SetStatusBanner(TEXT("НАТИВНЫЙ C++ БИЛД Р6 ГОТОВ • [P] Пауза+Съёмка • [F8] Скриншот без HUD • [LMB] АК-47 • [G] ГП-25 • [Q] Арта Д-30"), 5.5f);
	if (bDatasetCaptureMode)
	{
		EnsureDatasetDirReady();
		bCaptureCombatPaused = true;
		bAutoBarrage = false;
		for (const auto& Kv : Scenario.Buildings)
		{
			UncullAllComponentsForBuilding(Kv.Key);
		}
		SetStatusBanner(FString::Printf(TEXT("РЕЖИМ СЪЁМКИ ЭТАЖЕЙ И ЗДАНИЙ • Пауза [P] • [F8] Скриншот • [V] FPV-полёт • Кадров: %d"), DatasetSavedCount), 6.0f);
	}

	if (bAutoVerifyMode || bCaptureMothershipPlayerMode || bTestPlayerHuntMode || bTestHunterPpo80Mode || bDatasetCaptureMode)
	{
		AutoVerifyTimer = (bCaptureMothershipPlayerMode || bTestPlayerHuntMode || bTestHunterPpo80Mode || bDatasetCaptureSelfTest) ? 1.6f : 1.5f;
		bAutoBarrage = false;
	}

	ShotDelegateHandle = UGameViewportClient::OnScreenshotCaptured().AddWeakLambda(
		this,
		[this](int32 Width, int32 Height, const TArray<FColor>& Bitmap)
			{
				if (Width <= 0 || Height <= 0 || Bitmap.Num() <= 0) return;
				const bool bIsDatasetShot = !PendingDatasetShotPath.IsEmpty();
				const FString TargetPath = bIsDatasetShot ? PendingDatasetShotPath : PendingShotPath;
				if (TargetPath.IsEmpty()) return;

				TArray<FColor> Opaque = Bitmap;
				for (FColor& C : Opaque)
				{
					C.A = 255;
				}
				TArray<uint8> PngBytes;
				FImageUtils::CompressImageArray(Width, Height, Opaque, PngBytes);
				FFileHelper::SaveArrayToFile(PngBytes, *TargetPath);
				if (bIsDatasetShot)
				{
					const FString MetaPath = FPaths::ChangeExtension(TargetPath, TEXT("meta.json"));
					if (!PendingDatasetMetaJson.IsEmpty())
					{
						FFileHelper::SaveStringToFile(PendingDatasetMetaJson, *MetaPath, FFileHelper::EEncodingOptions::ForceUTF8WithoutBOM);
					}
					PendingDatasetShotPath.Reset();
					PendingDatasetMetaJson.Reset();
					DatasetCaptureHideFrames = 0;
					++DatasetSavedCount;
					if (PlayerPawn.IsValid())
					{
						PlayerPawn->SetSuppressWeaponView(false);
					}
					PlaySound2DImmediate(TEXT("recon_link_on"), 0.55f);
					SetStatusBanner(FString::Printf(TEXT("КАДР #%d СОХРАНЁН (%dx%d + 3D meta): %s"),
						DatasetSavedCount, Width, Height, *FPaths::GetCleanFilename(TargetPath)), 2.4f);
				}
				else
				{
					PendingShotPath.Reset();
				}
		}
	);
}

void APripyatP6CombatManager::EndPlay(const EEndPlayReason::Type EndPlayReason)
{
	GbPripyatAudioShuttingDown = true;
	GfPripyatDeferredExitTimer = -1.f;
	ScheduledSounds.Reset();
	FpvSys.StopAllDroneAudio();
	MothershipSys.StopDroneAudio();
	if (AmbienceComp && IsValid(AmbienceComp))
	{
		AmbienceComp->Stop();
		AmbienceComp = nullptr;
	}
	if (ShotDelegateHandle.IsValid())
	{
		UGameViewportClient::OnScreenshotCaptured().Remove(ShotDelegateHandle);
		ShotDelegateHandle.Reset();
	}
	WriteMatchReportJson(true);
	Super::EndPlay(EndPlayReason);
}

bool APripyatP6CombatManager::ReloadConfigHot()
{
	FString PathUsed;
	if (!Config.LoadFromDisk(PathUsed))
	{
		SetStatusBanner(TEXT("ОШИБКА: p6_native_config.json не найден!"), 3.0f);
		return false;
	}
	ApplyRenderCVars();
	SetStatusBanner(FString::Printf(TEXT("КОНФИГ ОБНОВЛЁН (%s): %d/%d-%d/%d-%d снар."),
		*FPaths::GetCleanFilename(PathUsed), Config.Stage0Shells, Config.Stage1MinShells, Config.Stage1MaxShells, Config.Stage2MinShells, Config.Stage2MaxShells), 3.4f);
	return true;
}

void APripyatP6CombatManager::ApplyRenderCVars()
{
	if (APlayerController* PC = UGameplayStatics::GetPlayerController(this, 0))
	{
		for (const FString& Cmd : Config.RenderCVars)
		{
			PC->ConsoleCommand(*Cmd, false);
		}
	}
}

void APripyatP6CombatManager::UpdateVisualPanoramaMode(bool bForceApply)
{
	const float RelCamZ = GetActiveCameraLoc().Z - Scenario.CityOffset.Z;
	const EP6CameraMode CurCam = PlayerPawn.IsValid() ? PlayerPawn->GetCameraMode() : EP6CameraMode::SoldierAK47;

	bool bWant = bWholeCityPanoramaActive;
	if (!bWant && (RelCamZ >= Config.PanoramaEnterHeightM * 100.f || CurCam == EP6CameraMode::ReconMothership))
	{
		bWant = true;
	}
	else if (bWant && RelCamZ <= Config.PanoramaExitHeightM * 100.f && CurCam != EP6CameraMode::ReconMothership)
	{
		bWant = false;
	}

	if (!bForceApply && (bWant == bWholeCityPanoramaActive))
	{
		return;
	}

	bWholeCityPanoramaActive = bWant;
	for (TWeakObjectPtr<AActor>& A : FarCityPanoramaActors)
	{
		if (A.IsValid())
		{
			SetPoolActorVisible(A.Get(), bWholeCityPanoramaActive);
		}
	}

	if (APlayerController* PC = UGameplayStatics::GetPlayerController(this, 0))
	{
		if (bWholeCityPanoramaActive)
		{
			PC->ConsoleCommand(*FString::Printf(TEXT("r.ViewDistanceScale %.2f"), Config.PanoramaViewDistScale), false);
			PC->ConsoleCommand(*FString::Printf(TEXT("r.StaticMeshLODDistanceScale %.2f"), Config.PanoramaLodDistScale), false);
			PC->ConsoleCommand(TEXT("foliage.LODDistanceScale 0.55"), false);
		}
		else
		{
			PC->ConsoleCommand(TEXT("r.ViewDistanceScale 0.95"), false);
			PC->ConsoleCommand(TEXT("r.StaticMeshLODDistanceScale 1.05"), false);
			PC->ConsoleCommand(TEXT("foliage.LODDistanceScale 0.80"), false);
		}
	}
}

static bool SelectUnobstructedCityRoofPoint(
	UWorld* W,
	const FP6ScenarioData& Scenario,
	bool bHasWG,
	float WGYawRad,
	const FVector2D& WGCenterXY,
	float WGMinLx,
	float WGMaxLx,
	float WGMinLy,
	float WGMaxLy,
	const TArray<AActor*>& PlayerIgnore,
	const AActor* PlayerAct,
	const FP6BuildingDesc& BDesc,
	TFunctionRef<bool(const FVector&)> IsInBreachFn,
	FVector& OutLoc,
	float& OutYawDeg,
	float& OutBestClearCm)
{
	const float CityCx = Scenario.CityOffset.X + 2276.f;
	const float CityCy = Scenario.CityOffset.Y - 1306.f;

	const float AxisYawRad = bHasWG ? WGYawRad : FMath::DegreesToRadians(BDesc.YawDeg);
	const float Cs = FMath::Cos(AxisYawRad);
	const float Sn = FMath::Sin(AxisYawRad);
	const FVector2D CenterXY = bHasWG ? WGCenterXY : FVector2D(BDesc.CenterWorld.X, BDesc.CenterWorld.Y);

	float MinLx = -0.5f * (BDesc.BoxMax.X - BDesc.BoxMin.X);
	float MaxLx = 0.5f * (BDesc.BoxMax.X - BDesc.BoxMin.X);
	float MinLy = -0.5f * (BDesc.BoxMax.Y - BDesc.BoxMin.Y);
	float MaxLy = 0.5f * (BDesc.BoxMax.Y - BDesc.BoxMin.Y);
	if (bHasWG)
	{
		MinLx = WGMinLx;
		MaxLx = WGMaxLx;
		MinLy = WGMinLy;
		MaxLy = WGMaxLy;
	}

	const FVector2D ToCity(CityCx - CenterXY.X, CityCy - CenterXY.Y);
	const float CityLx = ToCity.X * Cs + ToCity.Y * Sn;
	const float CityLy = -ToCity.X * Sn + ToCity.Y * Cs;

	TArray<FVector2D> CandsLocal;
	const float LyEdge = (CityLy >= 0.f) ? FMath::Max(0.f, MaxLy - 175.f) : FMath::Min(0.f, MinLy + 175.f);
	static const float LxOffsets[] = { 0.f, -950.f, 950.f, -1900.f, 1900.f, -2750.f, 2750.f };
	for (float LxRaw : LxOffsets)
	{
		const float Lx = FMath::Clamp(LxRaw, MinLx + 220.f, MaxLx - 220.f);
		CandsLocal.Add(FVector2D(Lx, LyEdge));
	}
	const float LxEdge = (CityLx >= 0.f) ? FMath::Max(0.f, MaxLx - 190.f) : FMath::Min(0.f, MinLx + 190.f);
	static const float LyOffsets[] = { 0.f, -280.f, 280.f };
	for (float LyRaw : LyOffsets)
	{
		const float Ly = FMath::Clamp(LyRaw, MinLy + 190.f, MaxLy - 190.f);
		CandsLocal.Add(FVector2D(LxEdge, Ly));
	}

	FCollisionQueryParams QP(SCENE_QUERY_STAT(P6RoofEdge), false);
	if (PlayerAct)
	{
		QP.AddIgnoredActor(PlayerAct);
	}
	QP.AddIgnoredActors(PlayerIgnore);

	bool bFound = false;
	OutBestClearCm = -1.f;
	for (const FVector2D& CL : CandsLocal)
	{
		const float Wx = CenterXY.X + CL.X * Cs - CL.Y * Sn;
		const float Wy = CenterXY.Y + CL.X * Sn + CL.Y * Cs;
		const FVector BreachProbe(Wx, Wy, BDesc.RoofZWorld + 20.f);
		if (IsInBreachFn(BreachProbe))
		{
			continue;
		}

		bool bNearRoofUnit = false;
		for (const FP6GarrisonUnit& U : Scenario.Units)
		{
			if (!U.bAlive)
			{
				continue;
			}
			const FVector UPos = U.BodyActor.IsValid() ? U.BodyActor->GetActorLocation() : U.SpawnLoc;
			if (UPos.Z >= BDesc.RoofZWorld - 120.f && FVector2D::Distance(FVector2D(UPos.X, UPos.Y), FVector2D(Wx, Wy)) < 180.f)
			{
				bNearRoofUnit = true;
				break;
			}
		}
		if (bNearRoofUnit)
		{
			continue;
		}

		float FloorZ = BDesc.RoofZWorld + 14.f;
		float FreeD = 6500.f;
		const float YawToCity = FMath::RadiansToDegrees(FMath::Atan2(CityCy - Wy, CityCx - Wx));

		if (W)
		{
			FHitResult DHit;
			const FVector DStart(Wx, Wy, BDesc.RoofZWorld + 380.f);
			const FVector DEnd(Wx, Wy, BDesc.RoofZWorld - 90.f);
			if (W->LineTraceSingleByChannel(DHit, DStart, DEnd, ECC_Visibility, QP))
			{
				if (DHit.ImpactPoint.Z > BDesc.RoofZWorld + 65.f)
				{
					continue;
				}
				FloorZ = DHit.ImpactPoint.Z + 12.f;
			}

			const FVector EyePt(Wx, Wy, FloorZ + 162.f);
			const FVector FwdDir = FRotator(-4.f, YawToCity, 0.f).Vector();
			FHitResult FHit;
			if (W->LineTraceSingleByChannel(FHit, EyePt, EyePt + FwdDir * 6500.f, ECC_Visibility, QP))
			{
				FreeD = FHit.Distance;
			}
		}

		if (FreeD > OutBestClearCm)
		{
			OutBestClearCm = FreeD;
			OutLoc = FVector(Wx, Wy, FloorZ);
			OutYawDeg = YawToCity;
			bFound = true;
		}
	}
	return bFound;
}

bool APripyatP6CombatManager::GetNineStoryRoofSpawn(FVector& OutLoc, float& OutYawDeg) const
{
	UWorld* W = GetWorld();
	const AActor* PlayerAct = PlayerPawn.IsValid() ? Cast<AActor>(PlayerPawn.Get()) : nullptr;
	auto BreachCheck = [this](const FVector& P) { return IsPointInBreach(P); };

	static const TCHAR* PrefKeys[] = { TEXT("res_72"), TEXT("res_70"), TEXT("res_81_w"), TEXT("res_78"), TEXT("res_95") };
	FVector BestLoc = FVector::ZeroVector;
	float BestYaw = -87.4f;
	float BestClear = -1.f;
	bool bAny = false;

	for (const TCHAR* K : PrefKeys)
	{
		const FString BKey(K);
		const FP6BuildingDesc* BDesc = Scenario.Buildings.Find(BKey);
		if (!BDesc) continue;

		FVector CandLoc = FVector::ZeroVector;
		float CandYaw = -87.4f;
		float CandClear = -1.f;
		const FP6WideBldgGeom* WG = WideBldgs.Find(BKey);
		if (SelectUnobstructedCityRoofPoint(
			W, Scenario,
			WG != nullptr,
			WG ? WG->YawRad : 0.f,
			WG ? WG->CenterXY : FVector2D::ZeroVector,
			WG ? WG->MinLx : 0.f,
			WG ? WG->MaxLx : 0.f,
			WG ? WG->MinLy : 0.f,
			WG ? WG->MaxLy : 0.f,
			PlayerIgnoreActors, PlayerAct, *BDesc, BreachCheck, CandLoc, CandYaw, CandClear))
		{
			if (CandClear >= 5500.f)
			{
				OutLoc = CandLoc;
				OutYawDeg = CandYaw;
				return true;
			}
			if (!bAny || CandClear > BestClear)
			{
				bAny = true;
				BestClear = CandClear;
				BestLoc = CandLoc;
				BestYaw = CandYaw;
			}
		}
	}
	if (bAny)
	{
		OutLoc = BestLoc;
		OutYawDeg = BestYaw;
		return true;
	}
	return false;
}

bool APripyatP6CombatManager::TryFindRoofClimbTarget(const FVector& PlayerLoc, FString& OutPromptRu, FVector& OutDestLoc, float& OutDestYawDeg) const
{
	OutPromptRu.Reset();
	const float RelZ = PlayerLoc.Z - Scenario.CityOffset.Z;
	const FString* BestKey = nullptr;
	const FP6BuildingDesc* BestB = nullptr;
	float BestDist = 1e9f;

	if (RelZ >= 1350.f)
	{
		for (const auto& Kv : Scenario.Buildings)
		{
			const FP6BuildingDesc& B = Kv.Value;
			if (!B.bIsResidential) continue;
			const float D = FVector2D::Distance(FVector2D(PlayerLoc.X, PlayerLoc.Y), FVector2D(B.CenterWorld.X, B.CenterWorld.Y));
			if (D < BestDist)
			{
				BestDist = D;
				BestKey = &Kv.Key;
				BestB = &B;
			}
		}
		if (BestB && BestDist < 7200.f)
		{
			FVector OutDir = FVector(PlayerLoc.X - BestB->CenterWorld.X, PlayerLoc.Y - BestB->CenterWorld.Y, 0.f).GetSafeNormal2D();
			if (OutDir.IsNearlyZero())
			{
				const float Yr = FMath::DegreesToRadians(BestB->YawDeg + 90.f);
				OutDir = FVector(FMath::Cos(Yr), FMath::Sin(Yr), 0.f);
			}
			float EdgeR = 0.5f * FMath::Min(BestB->BoxMax.X - BestB->BoxMin.X, BestB->BoxMax.Y - BestB->BoxMin.Y);
			if (BestKey)
			{
				if (const FP6WideBldgGeom* WG = WideBldgs.Find(*BestKey))
				{
					EdgeR = 0.5f * (WG->MaxLy - WG->MinLy);
				}
			}
			const FVector2D DropXY(BestB->CenterWorld.X + OutDir.X * (EdgeR + 650.f), BestB->CenterWorld.Y + OutDir.Y * (EdgeR + 650.f));
			OutDestLoc = FVector(DropXY.X, DropXY.Y, FastGroundZ(DropXY.X, DropXY.Y) + 4.f);
			OutDestYawDeg = FMath::RadiansToDegrees(FMath::Atan2(OutDir.Y, OutDir.X));
			OutPromptRu = FString::Printf(TEXT("[E] Спуститься по лестнице во двор (%s)"), *BestB->TitleRu);
			return true;
		}
		return false;
	}

	for (const auto& Kv : Scenario.Buildings)
	{
		const FP6BuildingDesc& B = Kv.Value;
		if (!B.bIsResidential) continue;
		float D2Box = 1e9f;
		if (const FP6WideBldgGeom* WG = WideBldgs.Find(Kv.Key))
		{
			const float Cs = FMath::Cos(WG->YawRad);
			const float Sn = FMath::Sin(WG->YawRad);
			const float Dx = PlayerLoc.X - WG->CenterXY.X;
			const float Dy = PlayerLoc.Y - WG->CenterXY.Y;
			const float Lx = Dx * Cs + Dy * Sn;
			const float Ly = -Dx * Sn + Dy * Cs;
			const float Ex = FMath::Max(0.f, FMath::Max(WG->MinLx - Lx, Lx - WG->MaxLx));
			const float Ey = FMath::Max(0.f, FMath::Max(WG->MinLy - Ly, Ly - WG->MaxLy));
			D2Box = FMath::Sqrt(Ex * Ex + Ey * Ey);
		}
		else
		{
			const float Ex = FMath::Max(0.f, FMath::Max(B.BoxMin.X - PlayerLoc.X, PlayerLoc.X - B.BoxMax.X));
			const float Ey = FMath::Max(0.f, FMath::Max(B.BoxMin.Y - PlayerLoc.Y, PlayerLoc.Y - B.BoxMax.Y));
			D2Box = FMath::Sqrt(Ex * Ex + Ey * Ey);
		}
		if (D2Box <= 580.f && D2Box < BestDist)
		{
			BestDist = D2Box;
			BestKey = &Kv.Key;
			BestB = &B;
		}
	}

	if (BestB && BestKey)
	{
		UWorld* W = GetWorld();
		const AActor* PlayerAct = PlayerPawn.IsValid() ? Cast<AActor>(PlayerPawn.Get()) : nullptr;
		auto BreachCheck = [this](const FVector& P) { return IsPointInBreach(P); };
		FVector RoofLoc = FVector::ZeroVector;
		float RoofYaw = -87.4f;
		float RoofClear = -1.f;
		const FP6WideBldgGeom* WG = WideBldgs.Find(*BestKey);
		if (SelectUnobstructedCityRoofPoint(
			W, Scenario,
			WG != nullptr,
			WG ? WG->YawRad : 0.f,
			WG ? WG->CenterXY : FVector2D::ZeroVector,
			WG ? WG->MinLx : 0.f,
			WG ? WG->MaxLx : 0.f,
			WG ? WG->MinLy : 0.f,
			WG ? WG->MaxLy : 0.f,
			PlayerIgnoreActors, PlayerAct, *BestB, BreachCheck, RoofLoc, RoofYaw, RoofClear))
		{
			OutDestLoc = RoofLoc;
			OutDestYawDeg = RoofYaw;
			OutPromptRu = FString::Printf(TEXT("[E] Подняться на крышу (%s • панорама города)"), *BestB->TitleRu);
			return true;
		}
	}
	return false;
}

namespace
{
	TWeakObjectPtr<UDirectionalLightComponent> GFillLightComp;
}

void APripyatP6CombatManager::DiscoverSceneActors()
{
	UWorld* W = GetWorld();
	if (!W)
	{
		return;
	}

	GridX0 = -30000.f + Scenario.CityOffset.X;
	GridX1 = 16000.f + Scenario.CityOffset.X;
	GridY0 = 10000.f + Scenario.CityOffset.Y;
	GridY1 = 44000.f + Scenario.CityOffset.Y;

	BaseSkyTint = FLinearColor(0.42f, 0.44f, 0.46f, 1.0f);
	BaseSunColor = FLinearColor(0.74f, 0.77f, 0.80f, 1.0f);
	BaseSkyColor = FLinearColor(0.76f, 0.79f, 0.82f, 1.0f);
	BaseSkyIntensity = 2.35f;
	BaseFogColor = FLinearColor(0.32f, 0.34f, 0.36f, 1.0f);
	BaseFogDensity = 0.0072f;

	UMaterialInterface* SkyMat = LoadObject<UMaterialInterface>(nullptr, TEXT("/Game/Pripyat2009/Materials/M_Zone_SkyDome.M_Zone_SkyDome"));
	CloudLightFuncMat = LoadObject<UMaterialInterface>(nullptr, TEXT("/Game/Pripyat2009/Materials/M_Zone_CloudLightFunc.M_Zone_CloudLightFunc"));
	UTextureCube* OvercastCube = LoadObject<UTextureCube>(nullptr, TEXT("/Game/Pripyat2009/DeadCityKit/Textures/T_Pri_OvercastSoil_Cube.T_Pri_OvercastSoil_Cube"));

	KeepAssetAlive(SkyMat);
	KeepAssetAlive(CloudLightFuncMat);
	KeepAssetAlive(OvercastCube);
	OvergrowthHISMs.Reset();
	P6TreeActors.Reset();
	SunLightComp = nullptr;
	GFillLightComp = nullptr;

	for (TActorIterator<AActor> It(W); It; ++It)
	{
		AActor* Act = *It;
		if (!Act)
		{
			continue;
		}
		if (Act->ActorHasTag(TEXT("Tag_DeadCityOvergrowth")))
		{
			PlayerIgnoreActors.AddUnique(Act);
			WorldOnlyIgnoreActors.AddUnique(Act);
			TArray<UHierarchicalInstancedStaticMeshComponent*> HComps;
			Act->GetComponents<UHierarchicalInstancedStaticMeshComponent>(HComps);
			for (UHierarchicalInstancedStaticMeshComponent* HC : HComps)
			{
				if (HC) OvergrowthHISMs.Add(HC);
			}
			continue;
		}
		const bool bIsSkyDome = Act->ActorHasTag(TEXT("Tag_ZoneSkyDome"));
		const bool bIsMist = Act->ActorHasTag(TEXT("Tag_ZoneMist"));
		const bool bIsSun = Act->ActorHasTag(TEXT("Tag_SunLight"));
		const bool bIsSkyLight = Act->ActorHasTag(TEXT("Tag_SkyLight"));
		const bool bIsFillLight = Act->ActorHasTag(TEXT("Tag_FillLight"));

		if (bIsSkyDome)
		{
			PlayerIgnoreActors.AddUnique(Act);
			WorldOnlyIgnoreActors.AddUnique(Act);
			if (UStaticMeshComponent* SMC = Act->FindComponentByClass<UStaticMeshComponent>())
			{
				SMC->SetMobility(EComponentMobility::Movable);
				SMC->SetCastShadow(false);
				SMC->SetCullDistance(0.f);
				if (SkyMat)
				{
					SkyDomeMID = SMC->CreateAndSetMaterialInstanceDynamicFromMaterial(0, SkyMat);
					if (SkyDomeMID.IsValid())
					{
						SkyDomeMID->SetVectorParameterValue(TEXT("SkyTint"), BaseSkyTint);
					}
				}
			}
			continue;
		}
		if (bIsMist || Act->IsA<AExponentialHeightFog>())
		{
			if (UExponentialHeightFogComponent* FC = Act->FindComponentByClass<UExponentialHeightFogComponent>())
			{
				FogComp = FC;
				FC->bEnableVolumetricFog = false;
				FC->SetFogDensity(BaseFogDensity);
				FC->SetStartDistance(3800.f);
				FC->SetFogHeightFalloff(0.16f);
				FC->SetFogInscatteringColor(BaseFogColor);
			}
			continue;
		}
		if (bIsFillLight)
		{
			if (UDirectionalLightComponent* LC = Act->FindComponentByClass<UDirectionalLightComponent>())
			{
				if (!GFillLightComp.IsValid())
				{
					GFillLightComp = LC;
					LC->SetMobility(EComponentMobility::Movable);
					LC->SetCastShadows(false);
					LC->SetLightFunctionMaterial(nullptr);
					LC->SetEnableLightShaftOcclusion(false);
					LC->SetEnableLightShaftBloom(false);
					LC->SetIntensity(1.05f);
					LC->SetLightColor(FLinearColor(0.62f, 0.66f, 0.70f, 1.f));
					LC->SetWorldRotation(FRotator(-62.f, Config.SunYawBaseDeg + 180.f, 0.f));
				}
				else
				{
					LC->SetIntensity(0.f);
					LC->SetCastShadows(false);
					LC->SetLightFunctionMaterial(nullptr);
				}
			}
			continue;
		}
		if (bIsSun)
		{
			if (UDirectionalLightComponent* LC = Act->FindComponentByClass<UDirectionalLightComponent>())
			{
				if (!SunLightComp.IsValid())
				{
					SunLightComp = LC;
					BaseSunColor = FLinearColor(0.74f, 0.77f, 0.80f, 1.f);
					LC->SetMobility(EComponentMobility::Movable);
					LC->SetCastShadows(true);
					LC->SetIntensity(1.25f);
					LC->SetLightColor(BaseSunColor);
					LC->SetWorldRotation(FRotator(Config.SunPitchBaseDeg, Config.SunYawBaseDeg, 0.f));
					LC->SetEnableLightShaftOcclusion(true);
					LC->SetOcclusionMaskDarkness(0.45f);
					LC->SetEnableLightShaftBloom(true);
					LC->SetBloomScale(Config.LightShaftBloomScale);
					LC->SetBloomThreshold(0.86f);
					if (CloudLightFuncMat)
					{
						LC->SetLightFunctionMaterial(CloudLightFuncMat);
						LC->SetLightFunctionScale(FVector(26000.f, 26000.f, 26000.f));
						LC->SetLightFunctionFadeDistance(145000.f);
					}
				}
				else if (!GFillLightComp.IsValid())
				{
					GFillLightComp = LC;
					LC->SetMobility(EComponentMobility::Movable);
					LC->SetCastShadows(false);
					LC->SetLightFunctionMaterial(nullptr);
					LC->SetEnableLightShaftOcclusion(false);
					LC->SetEnableLightShaftBloom(false);
					LC->SetIntensity(1.05f);
					LC->SetLightColor(FLinearColor(0.62f, 0.66f, 0.70f, 1.f));
					LC->SetWorldRotation(FRotator(-62.f, Config.SunYawBaseDeg + 180.f, 0.f));
				}
				else
				{
					LC->SetIntensity(0.f);
					LC->SetCastShadows(false);
					LC->SetLightFunctionMaterial(nullptr);
				}
			}
			continue;
		}
		if (bIsSkyLight || Act->IsA<ASkyLight>())
		{
			if (USkyLightComponent* SC = Act->FindComponentByClass<USkyLightComponent>())
			{
				SkyLightComp = SC;
				SC->SetMobility(EComponentMobility::Movable);
				BaseSkyIntensity = 2.35f;
				BaseSkyColor = FLinearColor(0.76f, 0.79f, 0.82f, 1.f);
				if (OvercastCube)
				{
					SC->SourceType = ESkyLightSourceType::SLS_SpecifiedCubemap;
					SC->Cubemap = OvercastCube;
				}
				SC->bLowerHemisphereIsBlack = false;
				SC->LowerHemisphereColor = FLinearColor(0.32f, 0.33f, 0.32f, 1.f);
				SC->SetIntensity(BaseSkyIntensity);
				SC->SetLightColor(BaseSkyColor);
				SC->RecaptureSky();
			}
			continue;
		}
		if (APostProcessVolume* PPV = Cast<APostProcessVolume>(Act))
		{
			PPV->bUnbound = true;
			PPV->Priority = 0.0f;
			PPV->Settings.bOverride_AutoExposureMinBrightness = true;
			PPV->Settings.AutoExposureMinBrightness = 1.0f;
			PPV->Settings.bOverride_AutoExposureMaxBrightness = true;
			PPV->Settings.AutoExposureMaxBrightness = 1.0f;
			PPV->Settings.bOverride_AutoExposureBias = true;
			PPV->Settings.AutoExposureBias = 0.12f;
			PPV->Settings.bOverride_ColorSaturation = true;
			PPV->Settings.ColorSaturation = FVector4(0.76f, 0.77f, 0.80f, 1.0f);
			PPV->Settings.bOverride_ColorContrast = true;
			PPV->Settings.ColorContrast = FVector4(0.97f, 0.97f, 0.98f, 1.0f);
			PPV->Settings.bOverride_BloomIntensity = true;
			PPV->Settings.BloomIntensity = 0.26f;
			PPV->Settings.bOverride_BloomThreshold = true;
			PPV->Settings.BloomThreshold = 1.35f;
			continue;
		}

		if (Act->ActorHasTag(TEXT("Tag_FarCityBuilding")) || Act->ActorHasTag(TEXT("Tag_FarCityTrees")))
		{
			FarCityPanoramaActors.Add(Act);
			WorldOnlyIgnoreActors.AddUnique(Act);
			SetPoolActorVisible(Act, false);
			continue;
		}

		if (Act->IsA<ASkeletalMeshActor>() || Act->ActorHasTag(TEXT("P6_SoldierSK")) || Act->ActorHasTag(TEXT("DefPool")))
		{
			Act->SetActorHiddenInGame(true);
			Act->SetActorLocation(FVector(0.f, 0.f, -19000.f));
			WorldOnlyIgnoreActors.AddUnique(Act);
			continue;
		}

		const FString ActNm = Act->GetName();
		bool bIsFoliageAct = ActNm.StartsWith(TEXT("Pripyat_Trees_"))
			|| ActNm.StartsWith(TEXT("Pripyat_Grass_"))
			|| ActNm.Contains(TEXT("Roof_Bush"))
			|| ActNm.Contains(TEXT("Roof_Tree"))
			|| Act->ActorHasTag(TEXT("TIER_roof_foliage"));
		if (!bIsFoliageAct)
		{
			if (UStaticMeshComponent* FSMC = Act->FindComponentByClass<UStaticMeshComponent>())
			{
				if (UStaticMesh* FSM = FSMC->GetStaticMesh())
				{
					const FString MNm = FSM->GetName();
					bIsFoliageAct = MNm.Contains(TEXT("Tree")) || MNm.Contains(TEXT("Bush")) || MNm.Contains(TEXT("Grass"));
				}
			}
		}
		if (bIsFoliageAct)
		{
			WorldOnlyIgnoreActors.AddUnique(Act);
			if (ActNm.StartsWith(TEXT("Pripyat_Trees_S")))
			{
				P6TreeActors.AddUnique(Act);
			}
			if (ActNm.Contains(TEXT("Roof_Bush")) || ActNm.Contains(TEXT("Roof_Tree")) || Act->ActorHasTag(TEXT("TIER_roof_foliage")))
			{
				PlayerIgnoreActors.AddUnique(Act);
			}
		}

		FString BKey, Tier;
		int32 Wing = 1;
		if (ExtractBuildingTagInfo(Act, BKey, Tier, Wing))
		{
			if (UStaticMeshComponent* SMC = Act->FindComponentByClass<UStaticMeshComponent>())
			{
				const FP6BuildingDesc* BDesc = Scenario.Buildings.Find(BKey);
				const bool bIsRes = BDesc ? BDesc->bIsResidential : false;
				if (bIsRes && Tier == TEXT("core"))
				{
					Act->SetActorHiddenInGame(true);
					SMC->SetVisibility(false, true);
					SMC->SetCastShadow(false);
				}
				const FBoxSphereBounds Bnd = SMC->Bounds;
				FP6BldgCompRec Rec;
				Rec.Comp = SMC;
				Rec.Origin = Bnd.Origin;
				Rec.Extent = Bnd.BoxExtent;
				Rec.Tier = Tier;
				Rec.Wing = Wing;
				BldgComps.FindOrAdd(BKey).Add(Rec);
			}
		}
	}

	ApplyBarrageAtmosphere(true);
}

void APripyatP6CombatManager::BakeGroundGrid()
{
	GroundGrid.SetNumZeroed(GridN * GridN);
	UWorld* W = GetWorld();
	if (!W)
	{
		return;
	}
	FCollisionQueryParams QP(SCENE_QUERY_STAT(P6GroundBake), true);
	QP.AddIgnoredActors(PlayerIgnoreActors);
	QP.AddIgnoredActors(WorldOnlyIgnoreActors);

	for (const auto& Kv : BldgComps)
	{
		for (const FP6BldgCompRec& Rec : Kv.Value)
		{
			if (Rec.Comp.IsValid() && Rec.Comp->GetOwner())
			{
				QP.AddIgnoredActor(Rec.Comp->GetOwner());
			}
		}
	}

	for (TActorIterator<AActor> It(W); It; ++It)
	{
		AActor* Act = *It;
		if (!Act) continue;
		const FString ANm = Act->GetName();
		bool bIgnore = ANm.Contains(TEXT("Trees")) || ANm.Contains(TEXT("Grass")) || Act->IsA<ASkeletalMeshActor>();
		if (!bIgnore)
		{
			if (UStaticMeshComponent* SMC = Act->FindComponentByClass<UStaticMeshComponent>())
			{
				if (UStaticMesh* SM = SMC->GetStaticMesh())
				{
					const FString MNm = SM->GetName();
					bIgnore = MNm.Contains(TEXT("Tree")) || MNm.Contains(TEXT("Bush")) || MNm.Contains(TEXT("Grass"));
				}
			}
		}
		if (bIgnore)
		{
			QP.AddIgnoredActor(Act);
		}
	}

	for (int32 i = 0; i < GridN; ++i)
	{
		const float Rx = FMath::Lerp(GridX0, GridX1, static_cast<float>(i) / static_cast<float>(GridN - 1));
		for (int32 j = 0; j < GridN; ++j)
		{
			const float Ry = FMath::Lerp(GridY0, GridY1, static_cast<float>(j) / static_cast<float>(GridN - 1));
			FHitResult Hit;
			float ZVal = -45.f + Scenario.CityOffset.Z;
			if (W->LineTraceSingleByChannel(Hit, FVector(Rx, Ry, 550.f + Scenario.CityOffset.Z), FVector(Rx, Ry, -2200.f + Scenario.CityOffset.Z), ECC_Visibility, QP))
			{
				const float HZ = Hit.ImpactPoint.Z;
				if (HZ >= -450.f + Scenario.CityOffset.Z && HZ <= 65.f + Scenario.CityOffset.Z)
				{
					ZVal = HZ;
				}
			}
			GroundGrid[i * GridN + j] = ZVal;
		}
	}
}

float APripyatP6CombatManager::FastGroundZ(float WorldX, float WorldY) const
{
	if (GroundGrid.Num() != GridN * GridN)
	{
		return -45.f + Scenario.CityOffset.Z;
	}
	const float CX = FMath::Clamp(WorldX, GridX0, GridX1);
	const float CY = FMath::Clamp(WorldY, GridY0, GridY1);
	const float Fx = ((CX - GridX0) / FMath::Max(1.f, GridX1 - GridX0)) * static_cast<float>(GridN - 1);
	const float Fy = ((CY - GridY0) / FMath::Max(1.f, GridY1 - GridY0)) * static_cast<float>(GridN - 1);
	const int32 Ix = FMath::Clamp(FMath::FloorToInt(Fx), 0, GridN - 2);
	const int32 Iy = FMath::Clamp(FMath::FloorToInt(Fy), 0, GridN - 2);
	const float Tx = Fx - static_cast<float>(Ix);
	const float Ty = Fy - static_cast<float>(Iy);
	const float Z00 = GroundGrid[Ix * GridN + Iy];
	const float Z10 = GroundGrid[(Ix + 1) * GridN + Iy];
	const float Z01 = GroundGrid[Ix * GridN + (Iy + 1)];
	const float Z11 = GroundGrid[(Ix + 1) * GridN + (Iy + 1)];
	return (Z00 * (1.f - Tx) + Z10 * Tx) * (1.f - Ty) + (Z01 * (1.f - Tx) + Z11 * Tx) * Ty;
}

void APripyatP6CombatManager::LoadAssetsAndAudio()
{
	BreachOpaqueMat = LoadObject<UMaterialInterface>(nullptr, TEXT("/Game/Pripyat2009/Materials/Breach/M_Master_Pri_Opaque_PBR_Breach.M_Master_Pri_Opaque_PBR_Breach"));
	BreachMaskedMat = LoadObject<UMaterialInterface>(nullptr, TEXT("/Game/Pripyat2009/Materials/Breach/M_Master_Pri_Masked_PBR_Breach.M_Master_Pri_Masked_PBR_Breach"));
	ArtyFlipMat = LoadObject<UMaterialInterface>(nullptr, TEXT("/Game/Pripyat2009/VFXKit/M_Arty_HE_Flipbook_64.M_Arty_HE_Flipbook_64"));
	ArtyTexA = LoadObject<UTexture2D>(nullptr, TEXT("/Game/Pripyat2009/VFXKit/Textures/T_Arty_HE_Flipbook_A.T_Arty_HE_Flipbook_A"));
	ArtyTexB = LoadObject<UTexture2D>(nullptr, TEXT("/Game/Pripyat2009/VFXKit/Textures/T_Arty_HE_Flipbook_B.T_Arty_HE_Flipbook_B"));
	ArtyTexC = LoadObject<UTexture2D>(nullptr, TEXT("/Game/Pripyat2009/VFXKit/Textures/T_Arty_HE_Flipbook_C.T_Arty_HE_Flipbook_C"));
	ArtyTexD_Smoke = LoadObject<UTexture2D>(nullptr, TEXT("/Game/Pripyat2009/VFXKit/Textures/T_Arty_HE_Flipbook_D_Smoke.T_Arty_HE_Flipbook_D_Smoke"));
	ScorchDecalMat = LoadObject<UMaterialInterface>(nullptr, TEXT("/Game/Pripyat2009/P6Sandbox/Materials/M_Battle_Scorch_Decal.M_Battle_Scorch_Decal"));
	RuinWingMesh = LoadObject<UStaticMesh>(nullptr, TEXT("/Game/Pripyat2009/BC2Showcase/SM_BC2_Ruin_P9_88_W1.SM_BC2_Ruin_P9_88_W1"));
	SeamScarMesh = LoadObject<UStaticMesh>(nullptr, TEXT("/Game/Pripyat2009/BC2Showcase/SM_BC2_P9_88_SeamScar.SM_BC2_P9_88_SeamScar"));
	KeepAssetAlive(BreachOpaqueMat);
	KeepAssetAlive(BreachMaskedMat);
	KeepAssetAlive(ArtyFlipMat);
	KeepAssetAlive(ArtyTexA);
	KeepAssetAlive(ArtyTexB);
	KeepAssetAlive(ArtyTexC);
	KeepAssetAlive(ArtyTexD_Smoke);
	KeepAssetAlive(ScorchDecalMat);
	KeepAssetAlive(RuinWingMesh);
	KeepAssetAlive(SeamScarMesh);
	if (RuinWingMesh)
	{
		const FBoxSphereBounds RB = RuinWingMesh->GetBounds();
		RuinMeshOrigin = RB.Origin;
		RuinMeshHalfExt = FVector(FMath::Max(100.f, RB.BoxExtent.X), FMath::Max(100.f, RB.BoxExtent.Y), FMath::Max(60.f, RB.BoxExtent.Z));
	}
	if (SeamScarMesh)
	{
		const FBoxSphereBounds SB = SeamScarMesh->GetBounds();
		ScarMeshOrigin = SB.Origin;
		ScarMeshHalfExt = FVector(FMath::Max(30.f, SB.BoxExtent.X), FMath::Max(100.f, SB.BoxExtent.Y), FMath::Max(100.f, SB.BoxExtent.Z));
	}

	DustStageMats.Reset();
	for (int32 i = 0; i < 8; ++i)
	{
		if (UMaterialInterface* DM = LoadObject<UMaterialInterface>(nullptr, *FString::Printf(TEXT("/Game/Pripyat2009/BC2Showcase/MI_BC2_Dust_F%02d.MI_BC2_Dust_F%02d"), i, i)))
		{
			DustStageMats.Add(DM);
			KeepAssetAlive(DM);
		}
	}
	SmokeStageMats.Reset();
	for (int32 i = 0; i < 16; ++i)
	{
		if (UMaterialInterface* SM = LoadObject<UMaterialInterface>(nullptr, *FString::Printf(TEXT("/Game/Pripyat2009/BC2Showcase/MI_BC2_Smoke_F%02d.MI_BC2_Smoke_F%02d"), i, i)))
		{
			SmokeStageMats.Add(SM);
			KeepAssetAlive(SM);
		}
	}

	struct FSndEntry { const TCHAR* Key; const TCHAR* Path; };
	static const FSndEntry SndMap[] = {
		{TEXT("shot0"), TEXT("/Game/Pripyat2009/AK47Kit/SFX_AK47_Shot.SFX_AK47_Shot")},
		{TEXT("shot1"), TEXT("/Game/Pripyat2009/AK47Kit/SFX_AK47_Shot_1.SFX_AK47_Shot_1")},
		{TEXT("shot2"), TEXT("/Game/Pripyat2009/AK47Kit/SFX_AK47_Shot_2.SFX_AK47_Shot_2")},
		{TEXT("shot3"), TEXT("/Game/Pripyat2009/AK47Kit/SFX_AK47_Shot_3.SFX_AK47_Shot_3")},
		{TEXT("tail"), TEXT("/Game/Pripyat2009/AK47Kit/SFX_AK47_Tail.SFX_AK47_Tail")},
		{TEXT("empty"), TEXT("/Game/Pripyat2009/AK47Kit/SFX_AK47_Empty.SFX_AK47_Empty")},
		{TEXT("reload_grab"), TEXT("/Game/Pripyat2009/AK47Kit/SFX_AK47_Reload_Grab.SFX_AK47_Reload_Grab")},
		{TEXT("reload_mag_out"), TEXT("/Game/Pripyat2009/AK47Kit/SFX_AK47_Reload_MagOut.SFX_AK47_Reload_MagOut")},
		{TEXT("reload_mag_in"), TEXT("/Game/Pripyat2009/AK47Kit/SFX_AK47_Reload_MagIn.SFX_AK47_Reload_MagIn")},
		{TEXT("reload_bolt"), TEXT("/Game/Pripyat2009/AK47Kit/SFX_AK47_Reload_Bolt.SFX_AK47_Reload_Bolt")},
		{TEXT("gp25_launch"), TEXT("/Game/Pripyat2009/AK47Kit/SFX_GP25_Launch.SFX_GP25_Launch")},
		{TEXT("gp25_boom"), TEXT("/Game/Pripyat2009/AK47Kit/SFX_GP25_Boom.SFX_GP25_Boom")},
		{TEXT("bullet_hit"), TEXT("/Game/Pripyat2009/AK47Kit/SFX_Bullet_Hit.SFX_Bullet_Hit")},
		{TEXT("resupply"), TEXT("/Game/Pripyat2009/AK47Kit/SFX_Medkit_Resupply.SFX_Medkit_Resupply")},
		{TEXT("hurt"), TEXT("/Game/Pripyat2009/AK47Kit/SFX_Player_Hurt.SFX_Player_Hurt")},
		{TEXT("wall_breach_1"), TEXT("/Game/Pripyat2009/AK47Kit/SFX_Wall_Breach_1.SFX_Wall_Breach_1")},
		{TEXT("wall_breach_2"), TEXT("/Game/Pripyat2009/AK47Kit/SFX_Wall_Breach_2.SFX_Wall_Breach_2")},
		{TEXT("footstep_1"), TEXT("/Game/Pripyat2009/AK47Kit/SFX_Footstep_1.SFX_Footstep_1")},
		{TEXT("footstep_2"), TEXT("/Game/Pripyat2009/AK47Kit/SFX_Footstep_2.SFX_Footstep_2")},
		{TEXT("footstep_3"), TEXT("/Game/Pripyat2009/AK47Kit/SFX_Footstep_3.SFX_Footstep_3")},
		{TEXT("footstep_4"), TEXT("/Game/Pripyat2009/AK47Kit/SFX_Footstep_4.SFX_Footstep_4")},
		{TEXT("arty_distant_shot"), TEXT("/Game/Pripyat2009/Audio/SFX_Arty_Distant_Fire.SFX_Arty_Distant_Fire")},
		{TEXT("arty_shell_flight_1"), TEXT("/Game/Pripyat2009/Audio/SFX_Arty_Shell_Flight_1.SFX_Arty_Shell_Flight_1")},
		{TEXT("arty_shell_flight_2"), TEXT("/Game/Pripyat2009/Audio/SFX_Arty_Shell_Flight_2.SFX_Arty_Shell_Flight_2")},
		{TEXT("arty_whistle"), TEXT("/Game/Pripyat2009/Audio/SFX_Arty_Incoming_Whistle.SFX_Arty_Incoming_Whistle")},
		{TEXT("arty_whistle_2"), TEXT("/Game/Pripyat2009/Audio/SFX_Arty_Incoming_Whistle_2.SFX_Arty_Incoming_Whistle_2")},
		{TEXT("arty_boom_close"), TEXT("/Game/Pripyat2009/Audio/SFX_Arty_Impact_Close.SFX_Arty_Impact_Close")},
		{TEXT("arty_boom_far"), TEXT("/Game/Pripyat2009/Audio/SFX_Arty_Impact_Far.SFX_Arty_Impact_Far")},
		{TEXT("arty_bldg_boom_1"), TEXT("/Game/Pripyat2009/Audio/SFX_Arty_Bldg_Blast_1.SFX_Arty_Bldg_Blast_1")},
		{TEXT("arty_bldg_boom_2"), TEXT("/Game/Pripyat2009/Audio/SFX_Arty_Bldg_Blast_2.SFX_Arty_Bldg_Blast_2")},
		{TEXT("arty_bldg_boom_far"), TEXT("/Game/Pripyat2009/Audio/SFX_Arty_Bldg_Blast_Far.SFX_Arty_Bldg_Blast_Far")},
		{TEXT("bldg_rubble_cascade"), TEXT("/Game/Pripyat2009/Audio/SFX_Bldg_Rubble_Cascade.SFX_Bldg_Rubble_Cascade")},
		{TEXT("arty_canyon_echo"), TEXT("/Game/Pripyat2009/Audio/SFX_Arty_Canyon_Echo.SFX_Arty_Canyon_Echo")},
		{TEXT("arty_radio_deny"), TEXT("/Game/Pripyat2009/Audio/SFX_Arty_Radio_Deny.SFX_Arty_Radio_Deny")},
		{TEXT("recon_mark"), TEXT("/Game/Pripyat2009/Audio/SFX_Recon_Mark.SFX_Recon_Mark")},
		{TEXT("war_city_ambience_loop"), TEXT("/Game/Pripyat2009/Audio/SFX_War_City_Ambience_Loop.SFX_War_City_Ambience_Loop")},
		{TEXT("aa_zu23_close"), TEXT("/Game/Pripyat2009/Audio/SFX_AA_ZU23_Burst_Close.SFX_AA_ZU23_Burst_Close")},
		{TEXT("aa_zu23_far"), TEXT("/Game/Pripyat2009/Audio/SFX_AA_ZU23_Burst_Far.SFX_AA_ZU23_Burst_Far")},
		{TEXT("aa_pickup_close"), TEXT("/Game/Pripyat2009/Audio/SFX_AA_PickupHMG_Close.SFX_AA_PickupHMG_Close")},
		{TEXT("aa_pickup_far"), TEXT("/Game/Pripyat2009/Audio/SFX_AA_PickupHMG_Far.SFX_AA_PickupHMG_Far")},
		{TEXT("aa_vulcan_close"), TEXT("/Game/Pripyat2009/Audio/SFX_AA_Vulcan_Burst_Close.SFX_AA_Vulcan_Burst_Close")},
		{TEXT("aa_vulcan_far"), TEXT("/Game/Pripyat2009/Audio/SFX_AA_Vulcan_Burst_Far.SFX_AA_Vulcan_Burst_Far")},
		{TEXT("aa_reload_clank"), TEXT("/Game/Pripyat2009/Audio/SFX_AA_Reload_Clank.SFX_AA_Reload_Clank")},
		{TEXT("aa_tracer_whiz"), TEXT("/Game/Pripyat2009/Audio/SFX_AA_Tracer_Whiz.SFX_AA_Tracer_Whiz")},
		{TEXT("ak_npc_close"), TEXT("/Game/Pripyat2009/Audio/SFX_AK47_NPC_Burst_Close.SFX_AK47_NPC_Burst_Close")},
		{TEXT("ak_npc_far"), TEXT("/Game/Pripyat2009/Audio/SFX_AK47_NPC_Burst_Far.SFX_AK47_NPC_Burst_Far")},
		{TEXT("ak_urban_echo"), TEXT("/Game/Pripyat2009/Audio/SFX_AK47_Urban_Echo.SFX_AK47_Urban_Echo")},
		{TEXT("heavy_collapse"), TEXT("/Game/Pripyat2009/Audio/SFX_Panelka_Collapse_Full.SFX_Panelka_Collapse_Full")},
		{TEXT("fpv_terrifying_loop"), TEXT("/Game/Pripyat2009/Audio/SFX_FPV_Terrifying_Loop.SFX_FPV_Terrifying_Loop")},
		{TEXT("mothership_heavy_loop"), TEXT("/Game/Pripyat2009/Audio/SFX_Mothership_Heavy_Loop.SFX_Mothership_Heavy_Loop")},
		{TEXT("fpv_arm_beep"), TEXT("/Game/Pripyat2009/Audio/SFX_FPV_Arm_Beep.SFX_FPV_Arm_Beep")},
		{TEXT("fpv_lock_beep"), TEXT("/Game/Pripyat2009/Audio/SFX_FPV_Lock_Beep.SFX_FPV_Lock_Beep")},
		{TEXT("fpv_manual_beep"), TEXT("/Game/Pripyat2009/Audio/SFX_FPV_Manual_Beep.SFX_FPV_Manual_Beep")},
		{TEXT("fpv_dive_scream"), TEXT("/Game/Pripyat2009/Audio/SFX_FPV_Dive_Scream.SFX_FPV_Dive_Scream")},
		{TEXT("fpv_bldg_blast_1"), TEXT("/Game/Pripyat2009/Audio/SFX_FPV_Bldg_Blast_1.SFX_FPV_Bldg_Blast_1")},
		{TEXT("fpv_bldg_blast_2"), TEXT("/Game/Pripyat2009/Audio/SFX_FPV_Bldg_Blast_2.SFX_FPV_Bldg_Blast_2")},
		{TEXT("fpv_static_burst"), TEXT("/Game/Pripyat2009/Audio/SFX_FPV_Static_Burst.SFX_FPV_Static_Burst")},
		{TEXT("recon_link_on"), TEXT("/Game/Pripyat2009/Audio/SFX_Recon_Link_On.SFX_Recon_Link_On")},
		{TEXT("recon_link_off"), TEXT("/Game/Pripyat2009/Audio/SFX_Recon_Link_Off.SFX_Recon_Link_Off")},
		{TEXT("recon_thermal_on"), TEXT("/Game/Pripyat2009/Audio/SFX_Recon_Thermal_On.SFX_Recon_Thermal_On")},
		{TEXT("recon_thermal_off"), TEXT("/Game/Pripyat2009/Audio/SFX_Recon_Thermal_Off.SFX_Recon_Thermal_Off")},
		{TEXT("recon_zoom_in"), TEXT("/Game/Pripyat2009/Audio/SFX_Recon_Zoom_In.SFX_Recon_Zoom_In")},
		{TEXT("recon_zoom_out"), TEXT("/Game/Pripyat2009/Audio/SFX_Recon_Zoom_Out.SFX_Recon_Zoom_Out")},
		{TEXT("signal_flare_launch"), TEXT("/Game/Pripyat2009/Audio/SFX_SignalFlare_Launch.SFX_SignalFlare_Launch")},
		{TEXT("signal_flare_burn"), TEXT("/Game/Pripyat2009/Audio/SFX_SignalFlare_Burn.SFX_SignalFlare_Burn")},
	};
	for (const FSndEntry& Kv : SndMap)
	{
		if (USoundBase* SB = LoadObject<USoundBase>(nullptr, Kv.Path))
		{
			Sounds.Add(FString(Kv.Key), SB);
			KeepAssetAlive(SB);
		}
	}

	BlastWaveMPC = LoadObject<UMaterialParameterCollection>(nullptr, TEXT("/Game/Pripyat2009/Materials/MPC_PripyatBlastWave.MPC_PripyatBlastWave"));
	KeepAssetAlive(BlastWaveMPC);

	Combat3DAttenuation = NewObject<USoundAttenuation>(this, TEXT("PripyatCombat3DAttenuation"));
	if (Combat3DAttenuation)
	{
		FSoundAttenuationSettings& Att = Combat3DAttenuation->Attenuation;
		Att.bAttenuate = true;
		Att.bSpatialize = true;
		Att.AttenuationShape = EAttenuationShape::Sphere;
		Att.AttenuationShapeExtents = FVector(750.f, 0.f, 0.f);
		Att.FalloffDistance = 140000.f;
		Att.bAttenuateWithLPF = true;
		Att.LPFRadiusMin = 3200.f;
		Att.LPFRadiusMax = 95000.f;
		Att.LPFFrequencyAtMin = 20000.f;
		Att.LPFFrequencyAtMax = 1650.f;
		KeepAssetAlive(Combat3DAttenuation);
	}
}

void APripyatP6CombatManager::SetPoolActorVisible(AActor* Act, bool bVisible)
{
	if (!Act) return;
	Act->SetActorHiddenInGame(!bVisible);
	TInlineComponentArray<UPrimitiveComponent*> Comps(Act);
	for (UPrimitiveComponent* C : Comps)
	{
		if (C) C->SetVisibility(bVisible, true);
	}
}

FVector APripyatP6CombatManager::GetActiveCameraLoc() const
{
	return PlayerPawn.IsValid() ? PlayerPawn->GetActiveCameraLocation() : GetPlayerWorldLoc();
}

void APripyatP6CombatManager::SpawnPools()
{
	UWorld* W = GetWorld();
	if (!W)
	{
		return;
	}
	const FVector Park(0.f, 0.f, -16200.f);
	FActorSpawnParameters Sp;
	Sp.SpawnCollisionHandlingOverride = ESpawnActorCollisionHandlingMethod::AlwaysSpawn;

	auto SpawnPoolMesh = [&](UStaticMesh* Mesh, UMaterialInterface* Mat, float CullDist, const FVector& Scale) -> AStaticMeshActor*
	{
		if (!Mesh) return nullptr;
		AStaticMeshActor* A = W->SpawnActor<AStaticMeshActor>(Park, FRotator::ZeroRotator, Sp);
		if (!A) return nullptr;
		A->SetMobility(EComponentMobility::Movable);
		A->SetActorHiddenInGame(true);
		if (UStaticMeshComponent* SMC = A->GetStaticMeshComponent())
		{
			SMC->SetMobility(EComponentMobility::Movable);
			SMC->SetStaticMesh(Mesh);
			if (Mat) SMC->SetMaterial(0, Mat);
			SMC->SetWorldScale3D(Scale);
			SMC->SetCastShadow(false);
			SMC->SetCollisionEnabled(ECollisionEnabled::NoCollision);
			SMC->SetCullDistance(CullDist);
			SMC->SetVisibility(false, true);
		}
		PlayerIgnoreActors.Add(A);
		WorldOnlyIgnoreActors.Add(A);
		return A;
	};

	UStaticMesh* QuadMesh = LoadObject<UStaticMesh>(nullptr, TEXT("/Game/Pripyat2009/BC2Showcase/SM_BC2_BillboardQuad.SM_BC2_BillboardQuad"));
	UStaticMesh* GroundCraterMesh = LoadObject<UStaticMesh>(nullptr, TEXT("/Game/Pripyat2009/BreachKit/SM_Artillery_GroundCrater.SM_Artillery_GroundCrater"));
	UStaticMesh* BldgCraterMesh = LoadObject<UStaticMesh>(nullptr, TEXT("/Game/Pripyat2009/BreachKit/SM_Artillery_BuildingCrater.SM_Artillery_BuildingCrater"));
	UStaticMesh* ArchRimMesh = LoadObject<UStaticMesh>(nullptr, TEXT("/Game/Pripyat2009/BreachKit/SM_Breach_ArchRim.SM_Breach_ArchRim"));
	UStaticMesh* CylMesh = LoadObject<UStaticMesh>(nullptr, TEXT("/Engine/BasicShapes/Cylinder.Cylinder"));
	UStaticMesh* ShellMesh = CylMesh ? CylMesh : LoadObject<UStaticMesh>(nullptr, TEXT("/Game/Pripyat2009/DefenseKit/SM_Def_Tracer.SM_Def_Tracer"));
	UMaterialInterface* BrightShellMat = LoadObject<UMaterialInterface>(nullptr, TEXT("/Game/Pripyat2009/Materials/M_VFX_BrightShell.M_VFX_BrightShell"));
	UMaterialInterface* TracerMat = BrightShellMat ? BrightShellMat : LoadObject<UMaterialInterface>(nullptr, TEXT("/Game/Pripyat2009/DefenseKit/M_Def_Tracer_Warm.M_Def_Tracer_Warm"));
	KeepAssetAlive(QuadMesh);
	KeepAssetAlive(GroundCraterMesh);
	KeepAssetAlive(BldgCraterMesh);
	KeepAssetAlive(ArchRimMesh);
	KeepAssetAlive(ShellMesh);
	KeepAssetAlive(TracerMat);

	for (int32 i = 0; i < 24; ++i)
	{
		if (AStaticMeshActor* Af = SpawnPoolMesh(QuadMesh, ArtyFlipMat, 58000.f, FVector(1.f, 10.f, 10.f)))
		{
			PoolFlipbooks.Add(Af);
			if (ArtyFlipMat && Af->GetStaticMeshComponent())
			{
				if (UMaterialInstanceDynamic* MID = Af->GetStaticMeshComponent()->CreateAndSetMaterialInstanceDynamicFromMaterial(0, ArtyFlipMat))
				{
					FlipMIDs.Add(Af, MID);
					KeepAssetAlive(MID);
				}
			}
		}
	}
	for (int32 i = 0; i < 20; ++i)
	{
		if (AStaticMeshActor* Ad = SpawnPoolMesh(QuadMesh, DustStageMats.Num() > 0 ? DustStageMats[0] : nullptr, 46000.f, FVector(1.f, 5.f, 5.f)))
		{
			PoolDustQuads.Add(Ad);
		}
		if (AStaticMeshActor* As = SpawnPoolMesh(QuadMesh, SmokeStageMats.Num() > 0 ? SmokeStageMats[0] : nullptr, 52000.f, FVector(1.f, 7.f, 7.f)))
		{
			PoolSmokeQuads.Add(As);
		}
	}
	for (int32 i = 0; i < 24; ++i)
	{
		UStaticMesh* RebM = LoadObject<UStaticMesh>(nullptr, *FString::Printf(TEXT("/Game/Pripyat2009/VFXKit/SM_VFX_RubbleRebar_%02d.SM_VFX_RubbleRebar_%02d"), i % 6, i % 6));
		KeepAssetAlive(RebM);
		if (AStaticMeshActor* Ash = SpawnPoolMesh(RebM, nullptr, 24000.f, FVector(1.5f, 1.5f, 1.5f)))
		{
			PoolShards.Add(Ash);
		}
	}
	for (int32 i = 0; i < 24; ++i)
	{
		if (AStaticMeshActor* Ashl = SpawnPoolMesh(ShellMesh, TracerMat, 220000.f, FVector(0.62f, 0.62f, 4.4f)))
		{
			PoolShells.Add(Ashl);
		}
	}
	for (int32 i = 0; i < 24; ++i)
	{
		if (AStaticMeshActor* Ag = SpawnPoolMesh(GroundCraterMesh, nullptr, 46000.f, FVector(1.f, 1.f, 1.f)))
		{
			PoolGroundCraters.Add(Ag);
		}
	}
	for (int32 i = 0; i < 18; ++i)
	{
		if (AStaticMeshActor* Ab = SpawnPoolMesh(BldgCraterMesh, nullptr, 48000.f, FVector(1.f, 1.f, 1.f)))
		{
			PoolBldgCraters.Add(Ab);
		}
	}
	for (int32 i = 0; i < 14; ++i)
	{
		if (AStaticMeshActor* Ar = SpawnPoolMesh(ArchRimMesh, nullptr, 42000.f, FVector(1.f, 1.f, 1.f)))
		{
			PoolArchRims.Add(Ar);
		}
	}
	for (int32 i = 0; i < 24; ++i)
	{
		if (AStaticMeshActor* Aru = SpawnPoolMesh(RuinWingMesh, nullptr, 68000.f, FVector(1.f, 1.f, 1.f)))
		{
			PoolSectionRuins.Add(Aru);
		}
		if (AStaticMeshActor* Asc = SpawnPoolMesh(SeamScarMesh, nullptr, 62000.f, FVector(1.f, 1.f, 1.f)))
		{
			PoolSeamScars.Add(Asc);
		}
	}
	for (int32 i = 0; i < 28; ++i)
	{
		if (ADecalActor* Da = W->SpawnActor<ADecalActor>(Park, FRotator::ZeroRotator, Sp))
		{
			Da->SetActorHiddenInGame(true);
			if (UDecalComponent* DC = Da->GetDecal())
			{
				DC->SetMobility(EComponentMobility::Movable);
				if (ScorchDecalMat) DC->SetDecalMaterial(ScorchDecalMat);
				DC->DecalSize = FVector(220.f, 380.f, 380.f);
				DC->SetFadeScreenSize(0.004f);
				DC->SetVisibility(false, true);
			}
			PoolScorchDecals.Add(Da);
		}
	}
	if (APointLight* Pl = W->SpawnActor<APointLight>(Park, FRotator::ZeroRotator, Sp))
	{
		FlashLightActor = Pl;
		Pl->SetActorHiddenInGame(true);
		if (UPointLightComponent* PLC = Pl->PointLightComponent)
		{
			PLC->SetMobility(EComponentMobility::Movable);
			PLC->SetCastShadows(false);
			PLC->SetIntensity(0.f);
			PLC->SetAttenuationRadius(3600.f);
			PLC->SetLightColor(FLinearColor(1.0f, 0.56f, 0.22f, 1.0f));
		}
	}

	// Persistent Fallen Leaves HISMs (airborne fluttering clusters + static ground layer)
	UStaticMesh* LeafMesh = LoadObject<UStaticMesh>(nullptr, TEXT("/Game/Pripyat2009/DeadCityKit/Meshes/SM_Pri_FallenLeafCluster.SM_Pri_FallenLeafCluster"));
	UMaterialInterface* LeafMat = LoadObject<UMaterialInterface>(nullptr, TEXT("/Game/Pripyat2009/DeadCityKit/Materials/MI_DC_FallenLeaves.MI_DC_FallenLeaves"));
	KeepAssetAlive(LeafMesh);
	KeepAssetAlive(LeafMat);

	auto MakeLeafHISM = [&](const TCHAR* Name, int32 StartCull, int32 EndCull) -> UHierarchicalInstancedStaticMeshComponent*
	{
		UHierarchicalInstancedStaticMeshComponent* C = NewObject<UHierarchicalInstancedStaticMeshComponent>(this, Name);
		if (!C) return nullptr;
		if (RootComponent) C->SetupAttachment(RootComponent);
		C->SetMobility(EComponentMobility::Movable);
		C->SetCollisionEnabled(ECollisionEnabled::NoCollision);
		C->SetGenerateOverlapEvents(false);
		C->SetCastShadow(false);
		C->bCastDynamicShadow = false;
		C->bEnableDensityScaling = false;
		C->SetCullDistances(StartCull, EndCull);
		if (LeafMesh) C->SetStaticMesh(LeafMesh);
		if (LeafMat) C->SetMaterial(0, LeafMat);
		C->RegisterComponent();
		return C;
	};
	FallingLeavesHISM = MakeLeafHISM(TEXT("FallingLeavesHISM"), 32000, 42000);
	GroundLeavesHISM = MakeLeafHISM(TEXT("GroundLeavesHISM"), 22000, 30000);

	IndexP6FoliageCanopies();
}

void APripyatP6CombatManager::SpawnGarrisonAndCrates()
{
	UWorld* W = GetWorld();
	if (!W)
	{
		return;
	}
	FActorSpawnParameters Sp;
	Sp.SpawnCollisionHandlingOverride = ESpawnActorCollisionHandlingMethod::AlwaysSpawn;

	for (FP6GarrisonUnit& U : Scenario.Units)
	{
		if (U.bIsSkeletal)
		{
			USkeletalMesh* SK = LoadObject<USkeletalMesh>(nullptr, *U.MeshPath);
			if (!SK) continue;
			KeepAssetAlive(SK);
			ASkeletalMeshActor* SA = W->SpawnActor<ASkeletalMeshActor>(U.SpawnLoc, FRotator(0.f, U.YawDeg, 0.f), Sp);
			if (!SA) continue;
			if (USkeletalMeshComponent* SKC = SA->GetSkeletalMeshComponent())
			{
				SKC->SetMobility(EComponentMobility::Movable);
				SKC->SetSkeletalMesh(SK);
				SKC->SetWorldScale3D(U.ScaleXYZ);
				SKC->SetCastShadow(false);
				SKC->SetCollisionEnabled(ECollisionEnabled::NoCollision);
				SKC->SetCullDistance(55000.f);
				SKC->VisibilityBasedAnimTickOption = EVisibilityBasedAnimTickOption::AlwaysTickPose;
				SKC->bEnableUpdateRateOptimizations = true;
				SKC->SetAnimationMode(EAnimationMode::AnimationBlueprint);
				SKC->SetAnimInstanceClass(UPripyatSoldierAnimInstance::StaticClass());
				SKC->InitAnim(true);
				if (!U.AnimPath.IsEmpty())
				{
					if (UAnimSequence* Seq = LoadObject<UAnimSequence>(nullptr, *U.AnimPath))
					{
						KeepAssetAlive(Seq);
					}
				}
			}
			U.BodyActor = SA;
			WorldOnlyIgnoreActors.Add(SA);
		}
		else
		{
			UStaticMesh* SM = LoadObject<UStaticMesh>(nullptr, *U.MeshPath);
			if (!SM) continue;
			KeepAssetAlive(SM);
			AStaticMeshActor* MA = W->SpawnActor<AStaticMeshActor>(U.SpawnLoc, FRotator(0.f, U.YawDeg, 0.f), Sp);
			if (!MA) continue;
			MA->SetMobility(EComponentMobility::Movable);
			if (UStaticMeshComponent* SMC = MA->GetStaticMeshComponent())
			{
				SMC->SetMobility(EComponentMobility::Movable);
				SMC->SetStaticMesh(SM);
				SMC->SetWorldScale3D(U.ScaleXYZ);
				SMC->SetCastShadow(false);
				SMC->SetCullDistance(68000.f);
				SMC->SetCollisionEnabled(U.Cls == TEXT("pickup_aa") ? ECollisionEnabled::QueryAndPhysics : ECollisionEnabled::NoCollision);
			}
			U.BodyActor = MA;
			WorldOnlyIgnoreActors.Add(MA);

			if (!U.TurretMeshPath.IsEmpty())
			{
				if (UStaticMesh* TM = LoadObject<UStaticMesh>(nullptr, *U.TurretMeshPath))
				{
					KeepAssetAlive(TM);
					const FRotator BodyRot(0.f, U.YawDeg, 0.f);
					const FVector TLoc = U.SpawnLoc + BodyRot.RotateVector(U.TurretOffset);
					if (AStaticMeshActor* TA = W->SpawnActor<AStaticMeshActor>(TLoc, BodyRot, Sp))
					{
						TA->SetMobility(EComponentMobility::Movable);
						if (UStaticMeshComponent* TSMC = TA->GetStaticMeshComponent())
						{
							TSMC->SetMobility(EComponentMobility::Movable);
							TSMC->SetStaticMesh(TM);
							TSMC->SetWorldScale3D(U.ScaleXYZ);
							TSMC->SetCastShadow(false);
							TSMC->SetCullDistance(68000.f);
							TSMC->SetCollisionEnabled(ECollisionEnabled::NoCollision);
						}
						U.TurretActor = TA;
						WorldOnlyIgnoreActors.Add(TA);
					}
				}
			}
		}
	}

	UStaticMesh* CrateSM = LoadObject<UStaticMesh>(nullptr, TEXT("/Game/Pripyat2009/AK47Kit/SM_FPS_SupplyCrate.SM_FPS_SupplyCrate"));
	KeepAssetAlive(CrateSM);
	if (CrateSM)
	{
		for (FP6SupplyCrate& C : Scenario.Crates)
		{
			if (AStaticMeshActor* CA = W->SpawnActor<AStaticMeshActor>(C.Loc, FRotator(0.f, C.YawDeg, 0.f), Sp))
			{
				CA->SetMobility(EComponentMobility::Movable);
				if (UStaticMeshComponent* SMC = CA->GetStaticMeshComponent())
				{
					SMC->SetMobility(EComponentMobility::Movable);
					SMC->SetStaticMesh(CrateSM);
					SMC->SetCollisionProfileName(TEXT("BlockAllDynamic"));
					SMC->SetCastShadow(true);
				}
				C.Actor = CA;
			}
		}
	}
}

void APripyatP6CombatManager::RegisterPlayerPawn(APripyatSoldierPawn* InPawn)
{
	PlayerPawn = InPawn;
	if (InPawn)
	{
		PlayerIgnoreActors.AddUnique(InPawn);
		WorldOnlyIgnoreActors.AddUnique(InPawn);
	}
}

void APripyatP6CombatManager::SetStatusBanner(const FString& MsgRu, float DurationS)
{
	StatusBannerRu = MsgRu;
	StatusBannerTimeLeft = DurationS;
}

void APripyatP6CombatManager::ToggleAutoBarrage()
{
	bAutoBarrage = !bAutoBarrage;
	NextAutoBarrageT = SimTime + 0.8f;
	SetStatusBanner(bAutoBarrage ? TEXT("АВТО-ОБСТРЕЛ Д-30 ПО Р6: ВКЛ (2→5-10→7-12)") : TEXT("АВТО-ОБСТРЕЛ Д-30 ПО Р6: ОТКЛ"), 2.4f);
}

void APripyatP6CombatManager::PlaySound2DImmediate(const FString& Key, float Vol, float Pitch)
{
	if (GbPripyatAudioShuttingDown || IsEngineExitRequested() || GIsRequestingExit)
	{
		return;
	}
	if (USoundBase* Snd = Sounds.FindRef(Key))
	{
		if (IsValid(Snd))
		{
			UGameplayStatics::PlaySound2D(this, Snd, Vol, Pitch);
		}
	}
}

void APripyatP6CombatManager::ScheduleSound2D(const FString& Key, float DelaySec, float Vol, float Pitch)
{
	if (GbPripyatAudioShuttingDown || IsEngineExitRequested() || GIsRequestingExit)
	{
		return;
	}
	if (DelaySec <= 0.01f)
	{
		PlaySound2DImmediate(Key, Vol, Pitch);
		return;
	}
	if (ScheduledSounds.Num() >= 48)
	{
		ScheduledSounds.RemoveAt(0);
	}
	FScheduledSound Item;
	Item.Key = Key;
	Item.DelayLeft = DelaySec;
	Item.Volume = Vol;
	Item.Pitch = Pitch;
	Item.bIs3D = false;
	ScheduledSounds.Add(Item);
}

void APripyatP6CombatManager::PlaySound3DImmediate(const FString& Key, const FVector& WorldLoc, float Vol, float Pitch)
{
	if (GbPripyatAudioShuttingDown || IsEngineExitRequested() || GIsRequestingExit)
	{
		return;
	}
	if (USoundBase* Snd = Sounds.FindRef(Key))
	{
		if (IsValid(Snd))
		{
			UGameplayStatics::PlaySoundAtLocation(this, Snd, WorldLoc, Vol, Pitch, 0.f, Combat3DAttenuation);
		}
	}
}

void APripyatP6CombatManager::ScheduleSound3D(const FString& Key, const FVector& WorldLoc, float DelaySec, float Vol, float Pitch)
{
	if (GbPripyatAudioShuttingDown || IsEngineExitRequested() || GIsRequestingExit)
	{
		return;
	}
	if (DelaySec <= 0.01f)
	{
		PlaySound3DImmediate(Key, WorldLoc, Vol, Pitch);
		return;
	}
	if (ScheduledSounds.Num() >= 64)
	{
		ScheduledSounds.RemoveAt(0);
	}
	FScheduledSound Item;
	Item.Key = Key;
	Item.DelayLeft = DelaySec;
	Item.Volume = Vol;
	Item.Pitch = Pitch;
	Item.bIs3D = true;
	Item.WorldLoc = WorldLoc;
	ScheduledSounds.Add(Item);
}

int32 APripyatP6CombatManager::GetNextPredictedStage() const
{
	if (!bHasLastAim || (SimTime - LastMissionTime) > Config.AdjustWindowS)
	{
		return 0;
	}
	return FMath::Clamp(LastStage + 1, 0, 2);
}

FString APripyatP6CombatManager::GetNextStageLabelRu() const
{
	const int32 St = GetNextPredictedStage();
	if (St == 0) return FString::Printf(TEXT("ПРИСТРЕЛКА (%d сн.)"), Config.Stage0Shells);
	if (St == 1) return FString::Printf(TEXT("КОРРЕКТИРОВКА (%d–%d сн.)"), Config.Stage1MinShells, Config.Stage1MaxShells);
	return FString::Printf(TEXT("БЕГЛЫЙ (%d–%d сн.)"), Config.Stage2MinShells, Config.Stage2MaxShells);
}

bool APripyatP6CombatManager::RequestFireMission(const FVector& AimWorld, bool bAutoBattery)
{
	if (ArtyCooldownLeftS > 0.f)
	{
		if (!bAutoBattery)
		{
			PlaySound2DImmediate(TEXT("arty_radio_deny"), 0.7f, 1.f);
			SetStatusBanner(FString::Printf(TEXT("Д-30 ПЕРЕЗАРЯЖАЕТСЯ (%.1f с)..."), ArtyCooldownLeftS), 1.4f);
		}
		return false;
	}

	// Check if aiming at a specific intact West/Mid/East section of a wide building
	FString AimWideBK;
	int32 AimWideSec = -1;
	bool bWideSectionAim = ClassifyWideBuildingSection(AimWorld, 360.f, AimWideBK, AimWideSec, nullptr);
	if (bWideSectionAim && CollapsedWideSections.Contains(FString::Printf(TEXT("%s:%d"), *AimWideBK, AimWideSec)))
	{
		bWideSectionAim = false;
	}

	FVector SeedAimWorld = AimWorld;
	float WideLx0 = 0.f, WideLx1 = 0.f, WideSafePadX = 0.f, WideRoofAimZ = AimWorld.Z;
	const FP6WideBldgGeom* AimWG = bWideSectionAim ? WideBldgs.Find(AimWideBK) : nullptr;
	if (bWideSectionAim && AimWG)
	{
		WideRoofAimZ = Scenario.Buildings.Contains(AimWideBK) ? Scenario.Buildings[AimWideBK].RoofZWorld : (AimWG->TopWorldZ - 220.f);
		const float CsW = FMath::Cos(AimWG->YawRad);
		const float SnW = FMath::Sin(AimWG->YawRad);
		const float DxW = AimWorld.X - AimWG->CenterXY.X;
		const float DyW = AimWorld.Y - AimWG->CenterXY.Y;
		const float LocX = DxW * CsW + DyW * SnW;
		const float LocY = -DxW * SnW + DyW * CsW;
		GetWideSectionBoundsLocal(*AimWG, AimWideSec, WideLx0, WideLx1);
		WideSafePadX = FMath::Min(850.f, 0.30f * (WideLx1 - WideLx0));
		const float ClampedX = FMath::Clamp(LocX, WideLx0 + WideSafePadX, WideLx1 - WideSafePadX);
		const float ClampedY = FMath::Clamp(LocY, AimWG->MinLy * 0.22f, AimWG->MaxLy * 0.22f);
		SeedAimWorld.X = AimWG->CenterXY.X + ClampedX * CsW - ClampedY * SnW;
		SeedAimWorld.Y = AimWG->CenterXY.Y + ClampedX * SnW + ClampedY * CsW;
		SeedAimWorld.Z = FMath::Max(SeedAimWorld.Z, WideRoofAimZ - 120.f);
	}

	// Seed player's crosshair aimpoint first so primary shell #0 strikes the aimed facade/sector
	TArray<FVector> AimPoints;
	AimPoints.Add(SeedAimWorld);
	for (const FP6GarrisonUnit& U : Scenario.Units)
	{
		if (!U.bAlive || U.Cls == TEXT("stugna_p"))
		{
			continue;
		}
		FVector UnitAimP = U.SpawnLoc + FVector(0.f, 0.f, 70.f);
		if (bWideSectionAim)
		{
			FString UWideBK;
			int32 UWideSec = -1;
			if (!ClassifyWideBuildingSection(U.SpawnLoc, 80.f, UWideBK, UWideSec, &AimWideBK) || UWideBK != AimWideBK || UWideSec != AimWideSec)
			{
				continue;
			}
			if (AimWG)
			{
				const float CsW = FMath::Cos(AimWG->YawRad);
				const float SnW = FMath::Sin(AimWG->YawRad);
				const float DxW = UnitAimP.X - AimWG->CenterXY.X;
				const float DyW = UnitAimP.Y - AimWG->CenterXY.Y;
				const float LocX = FMath::Clamp(DxW * CsW + DyW * SnW, WideLx0 + WideSafePadX, WideLx1 - WideSafePadX);
				const float LocY = FMath::Clamp(-DxW * SnW + DyW * CsW, AimWG->MinLy * 0.22f, AimWG->MaxLy * 0.22f);
				UnitAimP.X = AimWG->CenterXY.X + LocX * CsW - LocY * SnW;
				UnitAimP.Y = AimWG->CenterXY.Y + LocX * SnW + LocY * CsW;
				UnitAimP.Z = WideRoofAimZ - 80.f;
			}
		}
		if (FVector::DistSquared2D(UnitAimP, SeedAimWorld) <= 3400.f * 3400.f)
		{
			bool bTooClose = false;
			for (const FVector& Ex : AimPoints)
			{
				if (FVector::DistSquared(Ex, UnitAimP) < 400.f * 400.f)
				{
					bTooClose = true;
					break;
				}
			}
			if (!bTooClose)
			{
				AimPoints.Add(UnitAimP);
				if (AimPoints.Num() >= 6) break;
			}
		}
	}

	FVector Centroid = FVector::ZeroVector;
	for (const FVector& P : AimPoints) Centroid += P;
	Centroid /= static_cast<float>(AimPoints.Num());

	int32 Stage = 0;
	if (bHasLastAim && (SimTime - LastMissionTime) <= Config.AdjustWindowS)
	{
		const float DistM = FVector2D::Distance(FVector2D(Centroid.X, Centroid.Y), LastAimXY) * 0.01f;
		if (DistM <= Config.AdjustRadiusM)
		{
			Stage = FMath::Clamp(LastStage + 1, 0, 2);
		}
	}

	const int32 K = FMath::Max(1, AimPoints.Num());
	int32 NShells = Config.Stage0Shells;
	float SigA = 3.1f, SigC = 1.9f;
	if (Stage == 0)
	{
		NShells = Config.Stage0Shells;
		BiasAlongM = RandGauss(0.f, 4.5f);
		BiasCrossM = RandGauss(0.f, 2.8f);
	}
	else if (Stage == 1)
	{
		NShells = FMath::Clamp(K + 3, Config.Stage1MinShells, Config.Stage1MaxShells);
		BiasAlongM = BiasAlongM * 0.22f + RandGauss(0.f, 1.3f);
		BiasCrossM = BiasCrossM * 0.22f + RandGauss(0.f, 0.9f);
		SigA = 2.6f;
		SigC = 1.7f;
	}
	else
	{
		const bool bBldgAim = bWideSectionAim || !FindBuildingKeyForHit(nullptr, AimWorld).IsEmpty();
		NShells = (bBldgAim || K >= 3)
			? FMath::Clamp(9 + K, Config.FogMinShells, Config.Stage2MaxShells)
			: FMath::Clamp(6 + K, Config.Stage2MinShells, Config.FogMinShells - 1);
		if (bWideSectionAim)
		{
			BiasAlongM = FMath::Clamp(BiasAlongM * 0.10f + RandGauss(0.f, 0.35f), -1.1f, 1.1f);
			BiasCrossM = FMath::Clamp(BiasCrossM * 0.10f + RandGauss(0.f, 0.28f), -0.9f, 0.9f);
			SigA = 1.25f;
			SigC = 0.90f;
		}
		else
		{
			BiasAlongM = BiasAlongM * 0.20f + RandGauss(0.f, 0.8f);
			BiasCrossM = BiasCrossM * 0.20f + RandGauss(0.f, 0.55f);
			SigA = 2.0f;
			SigC = 1.35f;
		}
	}

	bHasLastAim = true;
	LastAimXY = FVector2D(Centroid.X, Centroid.Y);
	LastMissionTime = SimTime;
	LastStage = Stage;

	++MissionSeq;
	const FString StageRu = (Stage == 0) ? TEXT("ПРИСТРЕЛКА БАТАРЕИ") : (Stage == 1 ? TEXT("КОРРЕКТИРОВКА ВЕЕРА #1") : TEXT("БЕГЛЫЙ НА ПОРАЖЕНИЕ"));

	FActiveMission M;
	M.Id = MissionSeq;
	M.Stage = Stage;
	M.StageRu = StageRu;
	M.TotalShells = NShells;
	M.AimCentroid = Centroid;
	ActiveMissions.Add(M);

	FP6SalvoCard Card;
	Card.SalvoId = MissionSeq;
	Card.TotalShells = NShells;
	Card.StageRu = StageRu;
	Card.TimeLeft = 10.5f;
	SalvoCards.Insert(Card, 0);
	if (SalvoCards.Num() > 3) SalvoCards.SetNum(3);

	// Battery azimuth from southern off-map firing line
	const FVector BatXY(Scenario.CityOffset.X - 6000.f, Scenario.CityOffset.Y + 95000.f, 0.f);
	FVector Along = FVector(Centroid.X - BatXY.X, Centroid.Y - BatXY.Y, 0.f).GetSafeNormal();
	if (Along.IsNearlyZero()) Along = FVector(0.f, -1.f, 0.f);
	const FVector Cross(-Along.Y, Along.X, 0.f);

	float DelayAcc = 1.25f;
	for (int32 i = 0; i < NShells; ++i)
	{
		if (i > 0) DelayAcc += RandRange(0.24f, 0.48f);
		const FVector& AimP = AimPoints[i % K];
		const float Da = BiasAlongM + RandGauss(0.f, SigA);
		const float Dc = BiasCrossM + RandGauss(0.f, SigC);
		const FVector Nom = AimP + (Along * (Da * 100.f)) + (Cross * (Dc * 100.f));

		FIncomingShell Sh;
		Sh.MissionId = MissionSeq;
		Sh.SalvoShells = NShells;
		Sh.SalvoStage = Stage;
		Sh.Index = i;
		Sh.FireDelay = DelayAcc;
		Sh.Duration = RandRange(2.85f, 3.35f);
		Sh.NominalAim = Nom;
		Sh.AimTarget = AimP;
		Sh.GunAlong2D = Along;
		Sh.StartLoc = Nom + FVector(0.f, 0.f, 6800.f);
		Sh.ImpactLoc = Nom;
		if (PoolShells.Num() > 0)
		{
			AStaticMeshActor* SA = PoolShells[CursorShell % PoolShells.Num()].Get();
			++CursorShell;
			if (SA)
			{
				for (FIncomingShell& OldS : ActiveShells)
				{
					if (OldS.VisualActor.Get() == SA) OldS.VisualActor = nullptr;
				}
				SetPoolActorVisible(SA, false);
				Sh.VisualActor = SA;
			}
		}
		ActiveShells.Add(Sh);
	}

	ArtyCooldownLeftS = (Stage == 0) ? Config.Stage0CooldownS : Config.FullCooldownS;
	PlaySound2DImmediate(TEXT("recon_mark"), 0.65f, 1.0f);
	SetStatusBanner(FString::Printf(TEXT("ЗАЛП Д-30 #%d [%s]: %d снар."), MissionSeq, *StageRu, NShells), 3.0f);
	return true;
}

void APripyatP6CombatManager::DetonateShell(FIncomingShell& Sh)
{
	++TotalArtyImpacts;
	if (Sh.VisualActor.IsValid())
	{
		SetPoolActorVisible(Sh.VisualActor.Get(), false);
	}

	const float FloorZ = FastGroundZ(Sh.ImpactLoc.X, Sh.ImpactLoc.Y);
	const float DiamCm = RandRange(705.f, 760.f);

	FP6KillOBB BreachOBB;
	bool bHaveSixApt = false;
	if (Sh.bHitBuilding)
	{
		bHaveSixApt = MakeSixApartmentBreach(Sh.ImpactLoc, Sh.ImpactNorm, Sh.HitBKey, BreachOBB);
		if (!bHaveSixApt)
		{
			MakeBuildingCrater(Sh.ImpactLoc, Sh.ImpactNorm, DiamCm);
		}
	}
	else
	{
		SpawnGroundCrater(Sh.ImpactLoc, Sh.ImpactNorm, DiamCm);
	}

	SpawnArtilleryHEExplosion(Sh.ImpactLoc, Sh.ImpactNorm, FloorZ, Sh.bHitBuilding || bHaveSixApt, Sh.SalvoShells);
	RegisterAtmosphereImpact(Sh.SalvoShells);

	if (PlayerPawn.IsValid())
	{
		PlayerPawn->TriggerArtilleryBlastShake(Sh.ImpactLoc, Sh.SalvoShells, Sh.bHitBuilding || bHaveSixApt);
	}
	NotifyExplosionHotZone(Sh.ImpactLoc, Config.HotZoneRadiusM * 100.f, Config.HotZoneDurationS);

	// 3D speed-of-sound volumetric audio + dual canyon reflections across Pripyat courtyards
	const FVector Listener = PlayerPawn.IsValid() ? (PlayerPawn->GetActorLocation() + FVector(0.f, 0.f, 160.f)) : Sh.ImpactLoc;
	const float DistCm = FVector::Dist(Sh.ImpactLoc, Listener);
	const float ShockDelay = FMath::Clamp(DistCm / 34300.f, 0.f, 2.4f);
	const bool bClose = DistCm < 24000.f;
	if (Sh.bHitBuilding || bHaveSixApt)
	{
		ScheduleSound3D(bClose ? ((TotalArtyImpacts % 2 == 0) ? TEXT("arty_bldg_boom_1") : TEXT("arty_bldg_boom_2")) : TEXT("arty_bldg_boom_far"),
			Sh.ImpactLoc, ShockDelay, bClose ? 1.15f : 0.90f, FMath::FRandRange(0.94f, 1.05f));
		if ((SimTime - LastRubbleSfxT) >= 0.22f)
		{
			LastRubbleSfxT = SimTime;
			ScheduleSound3D(TEXT("bldg_rubble_cascade"), Sh.ImpactLoc, ShockDelay + 0.16f, bClose ? 1.0f : 0.72f);
		}
	}
	else
	{
		ScheduleSound3D(bClose ? TEXT("arty_boom_close") : TEXT("arty_boom_far"),
			Sh.ImpactLoc, ShockDelay, bClose ? 1.15f : 0.88f, FMath::FRandRange(0.94f, 1.05f));
	}
	ScheduleSound3D(TEXT("arty_canyon_echo"), Sh.ImpactLoc + FVector(4200.f, 2600.f, 900.f), ShockDelay + 0.24f, 0.78f, 0.98f);
	ScheduleSound3D(TEXT("arty_canyon_echo"), Sh.ImpactLoc + FVector(-3900.f, -2800.f, 1050.f), ShockDelay + 0.42f, 0.56f, 0.92f);

	// 3-zone 122mm OF-462 fragmentation + 100% 6-apartment collapse kill
	UWorld* W = GetWorld();
	FCollisionQueryParams QP(SCENE_QUERY_STAT(P6ArtyFrag), false);
	QP.AddIgnoredActors(WorldOnlyIgnoreActors);

	int32 KillsNow = 0, DmgNow = 0, SuppNow = 0;
	const FString AttStr = FString::Printf(TEXT("АРТА Д-30 #%d"), Sh.MissionId);
	const float FragR = Config.FragRadiusM;

	for (FP6GarrisonUnit& U : Scenario.Units)
	{
		if (!U.bAlive || U.Cls == TEXT("stugna_p"))
		{
			continue;
		}
		if (bHaveSixApt && PointInOBB(BreachOBB, U.SpawnLoc + FVector(0.f, 0.f, 75.f)))
		{
			++DmgNow;
			++KillsNow;
			const bool bCook = (U.Cls == TEXT("pickup_aa") || U.Cls == TEXT("aa_system"));
			NeutralizeUnit(U, AttStr, TEXT("arty_d30"), bCook ? TEXT("ОБРУШ.+БК") : TEXT("ОБРУШ. 6 КВ."), true);
			continue;
		}

		const float D_m = FVector::Dist(U.SpawnLoc, Sh.ImpactLoc) * 0.01f;
		if (D_m > FragR + 2.f)
		{
			continue;
		}
		FHitResult LosHit;
		const FVector LosStart = Sh.ImpactLoc + Sh.ImpactNorm * 48.f;
		const FVector LosEnd = U.SpawnLoc + FVector(0.f, 0.f, 92.f);
		const bool bHasLos = !W->LineTraceSingleByChannel(LosHit, LosStart, LosEnd, ECC_Visibility, QP);
		const bool bSameSlab = FMath::Abs(U.SpawnLoc.Z - Sh.ImpactLoc.Z) < 280.f;

		if (bSameSlab || bHasLos || D_m <= 16.f)
		{
			const bool bWasDucked = U.bDucked || (SimTime < U.SuppressedUntil);
			if (U.Cls == TEXT("soldier") && !bWasDucked) ++SuppNow;
			U.SuppressedUntil = FMath::Max(U.SuppressedUntil, SimTime + RandRange(16.f, 22.f));
			if (U.Cls == TEXT("soldier") && !U.bDucked && U.BodyActor.IsValid())
			{
				U.bDucked = true;
				U.SpawnLoc.Z = U.BaseLoc.Z - (U.Surface == TEXT("window") ? 36.f : 0.f);
				U.BodyActor->SetActorLocationAndRotation(U.SpawnLoc, FRotator(0.f, U.YawDeg, 0.f));
			}
		}

		if (!bHasLos && !(D_m <= 2.4f && bSameSlab)) continue;
		if (D_m > FragR) continue;

		float Dmg = 0.f;
		const float CoverMul = (U.Surface == TEXT("window")) ? 0.72f : ((U.Surface == TEXT("roof")) ? 0.90f : 1.0f);
		if (D_m <= 6.5f)
		{
			Dmg = RandRange(185.f, 245.f) * CoverMul;
		}
		else if (D_m <= 16.5f)
		{
			const float Frac = (D_m - 6.5f) / 10.f;
			if (FMath::FRand() <= (0.90f - 0.44f * Frac) * CoverMul)
			{
				Dmg = (128.f - 58.f * Frac) * CoverMul;
			}
		}
		else
		{
			const float Frac2 = (D_m - 16.5f) / 8.f;
			if (FMath::FRand() <= FMath::Max(0.08f, (0.34f - 0.22f * Frac2) * CoverMul))
			{
				Dmg = RandRange(35.f, 68.f) * CoverMul;
			}
		}
		if (Dmg <= 0.f) continue;

		U.HP -= Dmg;
		++DmgNow;
		if (U.HP <= 0.f)
		{
			++KillsNow;
			const FString Badge = (D_m <= 4.f) ? TEXT("ПРЯМОЕ") : ((U.Cls == TEXT("pickup_aa") || U.Cls == TEXT("aa_system")) ? TEXT("ВЗРЫВ БК") : TEXT("ОСКОЛКИ"));
			NeutralizeUnit(U, AttStr, TEXT("arty_d30"), Badge, true);
		}
		else if (U.Cls == TEXT("soldier"))
		{
			InfantrySys.NotifyUnitDamaged(U.Id, false);
		}
	}

	for (FP6SalvoCard& C : SalvoCards)
	{
		if (C.SalvoId == Sh.MissionId)
		{
			C.LandedShells++;
			C.Kills += KillsNow;
			C.Damaged += DmgNow;
			C.Suppressed += SuppNow;
			C.TimeLeft = 9.0f;
			break;
		}
	}
	for (int32 i = ActiveMissions.Num() - 1; i >= 0; --i)
	{
		if (ActiveMissions[i].Id == Sh.MissionId)
		{
			FActiveMission& M = ActiveMissions[i];
			M.Landed++;
			M.Kills += KillsNow;
			M.Damaged += DmgNow;
			M.Suppressed += SuppNow;
			const float MissM = FVector2D::Distance(FVector2D(Sh.ImpactLoc.X, Sh.ImpactLoc.Y), FVector2D(Sh.AimTarget.X, Sh.AimTarget.Y)) * 0.01f;
			M.MissListM.Add(MissM);

			// Track 90% rapid-fire concentration on West / Mid / East third of wide buildings
			const FString* HintPtr = Sh.HitBKey.IsEmpty() ? nullptr : &Sh.HitBKey;
			FString HitWideBK;
			int32 HitSecIdx = -1;
			if (ClassifyWideBuildingSection(Sh.ImpactLoc, 340.f, HitWideBK, HitSecIdx, HintPtr))
			{
				const FString SecKey = FString::Printf(TEXT("%s:%d"), *HitWideBK, HitSecIdx);
				if (!CollapsedWideSections.Contains(SecKey))
				{
					const int32 HitsInSec = ++M.SectionHitCounts.FindOrAdd(SecKey);
					const bool bRapid = (M.Stage >= 2) || (M.TotalShells >= Config.RapidCollapseMinShells);
					const int32 NeedHits = FMath::Max(1, FMath::CeilToInt(static_cast<float>(M.TotalShells) * Config.SectionCollapseHitRatio - 0.01f));
					if (bRapid && HitsInSec >= NeedHits)
					{
						TriggerWideSectionCollapse(HitWideBK, HitSecIdx, M.Id);
					}
				}
			}

			if (M.Landed >= M.TotalShells)
			{
				float BestM = MissM;
				for (float V : M.MissListM) BestM = FMath::Min(BestM, V);
				const FString Comp = CompassRu((Sh.ImpactLoc.X - M.AimCentroid.X) * 0.01f, (Sh.ImpactLoc.Y - M.AimCentroid.Y) * 0.01f);
				SetStatusBanner(FString::Printf(TEXT("БДА [%s]: уничт. %d, подб. %d, подавл. %d | мин. %.1f м (%s)"),
					*M.StageRu, M.Kills, M.Damaged, M.Suppressed, BestM, *Comp), 3.4f);
				ActiveMissions.RemoveAt(i);
			}
			break;
		}
	}
}

void APripyatP6CombatManager::RegisterAtmosphereImpact(int32 SalvoShells)
{
	if (SalvoShells >= Config.CrimsonMinShells)
	{
		const float TargetC = (SalvoShells >= Config.FogMinShells) ? 1.0f : 0.82f;
		CrimsonTarget = FMath::Min(TargetC, FMath::Max(CrimsonTarget, 0.42f) + 0.20f);
		CrimsonHoldLeft = FMath::Max(CrimsonHoldLeft, Config.CrimsonHoldS);
	}
	if (SalvoShells >= Config.FogMinShells)
	{
		BarrageFogTarget = FMath::Min(1.0f, FMath::Max(BarrageFogTarget, 0.36f) + 0.16f);
		BarrageFogHoldLeft = FMath::Max(BarrageFogHoldLeft, Config.FogHoldS);
	}
}

void APripyatP6CombatManager::ApplyBarrageAtmosphere(bool bForceReset)
{
	const float CA = bForceReset ? 0.f : FMath::Clamp(CrimsonAlpha, 0.f, 1.f);
	const float FA = bForceReset ? 0.f : FMath::Clamp(BarrageFogAlpha, 0.f, 1.f);

	const float SunPitch = Config.bDynamicSunCycle
		? (Config.SunPitchBaseDeg + FMath::Sin(SimTime * 0.035f) * Config.SunPitchAmpDeg)
		: Config.SunPitchBaseDeg;
	const float SunYaw = Config.bDynamicSunCycle
		? (Config.SunYawBaseDeg + SimTime * Config.SunDriftDegPerSec)
		: Config.SunYawBaseDeg;
	const FRotator SunRot(SunPitch, SunYaw, 0.f);
	const FVector SunFwd = SunRot.Vector();

	const float Den = BaseFogDensity + FMath::Max(0.f, Config.FogPeakDensity - BaseFogDensity) * FA + (0.0025f * CA * (1.f - FA));
	const float StartD = 3800.f * (1.f - 0.90f * FA);
	const float Falloff = 0.16f - 0.075f * FA;
	const FLinearColor AshFC = FMath::Lerp(BaseFogColor, FLinearColor(0.50f, 0.49f, 0.47f, 1.f), FMath::Min(1.f, FA * 1.15f));
	const FLinearColor FinFC = FMath::Lerp(AshFC, FLinearColor(0.68f, 0.22f, 0.17f, 1.f), CA * (0.65f + 0.35f * FA));

	if (SkyDomeMID.IsValid())
	{
		const FLinearColor SkyC = FMath::Lerp(BaseSkyTint, Config.CrimsonSkyRGB, CA);
		SkyDomeMID->SetVectorParameterValue(TEXT("SkyTint"), SkyC);
		SkyDomeMID->SetVectorParameterValue(TEXT("SunDir"), FLinearColor(-SunFwd.X, -SunFwd.Y, -SunFwd.Z, 1.f));
		SkyDomeMID->SetVectorParameterValue(TEXT("HorizonTint"), FinFC);
		SkyDomeMID->SetScalarParameterValue(TEXT("CrimsonMix"), CA);
		SkyDomeMID->SetScalarParameterValue(TEXT("CloudSpeed"), Config.CloudWindSpeed);
	}
	if (SkyLightComp.IsValid())
	{
		const FLinearColor SkC = FMath::Lerp(BaseSkyColor, FLinearColor(1.00f, 0.48f, 0.38f, 1.f), CA * 0.78f);
		SkyLightComp->SetIntensity(BaseSkyIntensity * (1.f + 0.30f * CA));
		SkyLightComp->SetLightColor(SkC);
	}
	if (SunLightComp.IsValid())
	{
		const FLinearColor SnC = FMath::Lerp(BaseSunColor, FLinearColor(1.00f, 0.58f, 0.44f, 1.f), CA * 0.75f);
		SunLightComp->SetLightColor(SnC);
		SunLightComp->SetWorldRotation(SunRot);
		SunLightComp->SetBloomScale(Config.LightShaftBloomScale * (1.f - 0.75f * FA));
	}
	if (GFillLightComp.IsValid())
	{
		const FLinearColor FlC = FMath::Lerp(FLinearColor(0.62f, 0.66f, 0.70f, 1.f), FLinearColor(0.96f, 0.52f, 0.42f, 1.f), CA * 0.70f);
		GFillLightComp->SetLightColor(FlC);
		GFillLightComp->SetWorldRotation(FRotator(-62.f, SunYaw + 180.f, 0.f));
	}
	if (FogComp.IsValid())
	{
		FogComp->bEnableVolumetricFog = false;
		FogComp->SetFogDensity(Den);
		FogComp->SetStartDistance(StartD);
		FogComp->SetFogHeightFalloff(Falloff);
		FogComp->SetFogInscatteringColor(FinFC);
	}
}

void APripyatP6CombatManager::SpawnArtilleryHEExplosion(const FVector& ImpLoc, const FVector& ImpNorm, float FloorZ, bool bBldgHit, int32 SalvoShells)
{
	const int32 Tier = (SalvoShells < Config.CrimsonMinShells) ? 1 : ((SalvoShells < Config.FogMinShells) ? 2 : 3);
	const FVector CamLoc = GetActiveCameraLoc();
	const float CamDist = FVector::Dist2D(CamLoc, ImpLoc);

	if (FlashLightActor.IsValid() && CamDist < 22000.f)
	{
		FlashLightActor->SetActorHiddenInGame(false);
		FlashLightActor->SetActorLocation(ImpLoc + ImpNorm * 160.f + FVector(0.f, 0.f, 200.f));
		if (UPointLightComponent* PLC = FlashLightActor->PointLightComponent)
		{
			PLC->SetIntensity(42000.f);
		}
		FlashTimer = 0.18f;
	}

	auto LaunchLayer = [&](UTexture2D* Tex, float Delay, float F0, float FPow, const FVector& L, const FVector& V, float S0, float S1, float Dur, float FlashPk, float AlphaPk, const FLinearColor& Tint, float SmokeMul)
	{
		if (PoolFlipbooks.Num() == 0) return;
		AStaticMeshActor* Af = PoolFlipbooks[CursorFlipbook % PoolFlipbooks.Num()].Get();
		++CursorFlipbook;
		if (!Af) return;
		for (int32 i = ActiveFlipbooks.Num() - 1; i >= 0; --i)
		{
			if (ActiveFlipbooks[i].Actor.Get() == Af) ActiveFlipbooks.RemoveAt(i);
		}
		UMaterialInstanceDynamic* MID = FlipMIDs.FindRef(Af);
		if (MID)
		{
			if (Tex) MID->SetTextureParameterValue(TEXT("FlipbookTex"), Tex);
			MID->SetVectorParameterValue(TEXT("SmokeTint"), Tint);
			MID->SetScalarParameterValue(TEXT("SmokeTintMul"), SmokeMul);
			MID->SetScalarParameterValue(TEXT("Frame"), F0);
			MID->SetScalarParameterValue(TEXT("FlashBoost"), FlashPk);
			MID->SetScalarParameterValue(TEXT("AlphaMul"), AlphaPk);
		}
		const float RollDeg = RandRange(-14.f, 14.f);
		Af->SetActorLocationAndRotation(L, FaceCamRot(L, CamLoc, RollDeg));
		if (UStaticMeshComponent* SMC = Af->GetStaticMeshComponent())
		{
			SMC->SetWorldScale3D(FVector(1.f, S0, S0));
		}
		SetPoolActorVisible(Af, Delay <= 0.f);

		FActiveFlipbook Rec;
		Rec.Actor = Af;
		Rec.MID = MID;
		Rec.Delay = Delay;
		Rec.FrameStart = F0;
		Rec.FramePow = FPow;
		Rec.FlashPeak = FlashPk;
		Rec.AlphaPeak = AlphaPk;
		Rec.Duration = Dur;
		Rec.Loc = L;
		Rec.Vel = V;
		Rec.Scale0 = S0;
		Rec.Scale1 = S1;
		Rec.RollDeg = RollDeg;
		Rec.bShown = (Delay <= 0.f);
		ActiveFlipbooks.Add(Rec);
	};

	const float TSc = (Tier == 1) ? 0.90f : ((Tier == 2) ? 1.04f : 1.15f);
	UTexture2D* Tex1 = (ArtyTexC && (CursorFlipbook % 2 == 1)) ? ArtyTexC : (ArtyTexA ? ArtyTexA : ArtyTexB);
	UTexture2D* Tex2 = ArtyTexB ? ArtyTexB : ArtyTexA;
	const FVector Wind(210.f, -150.f, 0.f);

	LaunchLayer(Tex1, 0.f, 3.f, 0.56f,
		FVector(ImpLoc.X + ImpNorm.X * 145.f, ImpLoc.Y + ImpNorm.Y * 145.f, FMath::Max(FloorZ + 135.f, ImpLoc.Z + 75.f)),
		FVector(ImpNorm.X * (bBldgHit ? 260.f : 85.f), ImpNorm.Y * (bBldgHit ? 260.f : 85.f), 410.f) + Wind,
		9.8f * TSc, 23.0f * TSc, Tier == 1 ? 1.80f : (Tier == 2 ? 1.95f : 2.08f), 4.2f, Tier == 1 ? 0.92f : 0.96f,
		FLinearColor(0.88f, 0.84f, 0.80f, 1.f), 0.85f);

	LaunchLayer(Tex2, 0.03f, 10.f, 0.60f,
		FVector(ImpLoc.X + ImpNorm.X * 245.f, ImpLoc.Y + ImpNorm.Y * 245.f, FMath::Max(FloorZ + 175.f, ImpLoc.Z + 125.f)),
		FVector(ImpNorm.X * (bBldgHit ? 480.f : 160.f), ImpNorm.Y * (bBldgHit ? 480.f : 160.f), FMath::Max(210.f, ImpNorm.Z * 310.f + 250.f)) + Wind * 1.2f,
		10.4f * TSc, 25.0f * TSc, Tier == 1 ? 2.15f : (Tier == 2 ? 2.45f : 2.65f), 2.4f, Tier == 1 ? 0.85f : 0.94f,
		FLinearColor(0.72f, 0.68f, 0.64f, 1.f), 0.80f);

	if (Tier >= 2)
	{
		UTexture2D* TexSmoke = ArtyTexD_Smoke ? ArtyTexD_Smoke : Tex2;
		LaunchLayer(TexSmoke, Tier == 2 ? 0.14f : 0.12f, Tier == 2 ? 8.f : 6.f, Tier == 2 ? 0.72f : 0.78f,
			FVector(ImpLoc.X + ImpNorm.X * 195.f, ImpLoc.Y + ImpNorm.Y * 195.f, FMath::Max(FloorZ + 210.f, ImpLoc.Z + 165.f)),
			FVector(ImpNorm.X * 120.f, ImpNorm.Y * 120.f, Tier == 2 ? 320.f : 385.f) + Wind * 1.8f,
			Tier == 2 ? 12.0f : 13.8f, Tier == 2 ? 30.0f : 36.5f, Tier == 2 ? 4.20f : 5.40f, 0.35f, Tier == 2 ? 0.90f : 0.95f,
			Tier == 2 ? FLinearColor(0.46f, 0.44f, 0.42f, 1.f) : FLinearColor(0.38f, 0.36f, 0.35f, 1.f), 0.95f);
	}

	SpawnSmokePuff(FVector(ImpLoc.X + ImpNorm.X * 170.f, ImpLoc.Y + ImpNorm.Y * 170.f, FMath::Max(FloorZ + 185.f, ImpLoc.Z)),
		FVector(ImpNorm.X * 320.f, ImpNorm.Y * 320.f, 165.f) + Wind, 4.8f, 12.8f, Tier == 1 ? 2.4f : 3.2f, true);

	if (Tier >= 2)
	{
		const int32 NCols = (Tier == 2) ? 1 : 2;
		for (int32 c = 0; c < NCols; ++c)
		{
			const float Ang = RandRange(0.f, 2.f * PI);
			SpawnSmokePuff(
				FVector(ImpLoc.X + FMath::Cos(Ang) * (120.f + 140.f * c), ImpLoc.Y + FMath::Sin(Ang) * (120.f + 140.f * c), FMath::Max(FloorZ + 220.f, ImpLoc.Z + 140.f)),
				FVector(FMath::Cos(Ang) * 90.f, FMath::Sin(Ang) * 90.f, Tier == 2 ? 230.f : 275.f) + Wind * 1.5f,
				Tier == 2 ? 6.8f : 8.2f, Tier == 2 ? 21.0f : 27.5f, Tier == 2 ? 10.5f : 16.0f, false);
		}
	}

	const int32 NShards = (CamDist < 16000.f) ? (Tier == 1 ? 3 : 5) : 1;
	SpawnShardBurst(ImpLoc, ImpNorm, FloorZ, NShards);
	TriggerFoliageBlastWave(ImpLoc, FloorZ, SalvoShells);
}

void APripyatP6CombatManager::SpawnGroundCrater(const FVector& Loc, const FVector& Norm, float DiamCm)
{
	if (PoolGroundCraters.Num() > 0)
	{
		if (AStaticMeshActor* A = PoolGroundCraters[CursorGroundCrater % PoolGroundCraters.Num()].Get())
		{
			++CursorGroundCrater;
			const float Sc = FMath::Max(0.55f, DiamCm / 730.f);
			A->SetActorScale3D(FVector(Sc, Sc, Sc));
			A->SetActorLocationAndRotation(Loc, FRotator(0.f, RandRange(0.f, 360.f), 0.f));
			SetPoolActorVisible(A, true);
		}
	}
	SpawnScorchDecal(Loc, Norm, DiamCm * 0.56f);
}

void APripyatP6CombatManager::SpawnScorchDecal(const FVector& Loc, const FVector& Norm, float RadiusCm)
{
	if (PoolScorchDecals.Num() == 0) return;
	if (ADecalActor* Da = PoolScorchDecals[CursorScorch % PoolScorchDecals.Num()].Get())
	{
		++CursorScorch;
		FRotator Rot = (-Norm).Rotation();
		Rot.Roll = RandRange(0.f, 360.f);
		Da->SetActorLocationAndRotation(Loc, Rot);
		Da->SetActorHiddenInGame(false);
		if (UDecalComponent* DC = Da->GetDecal())
		{
			const float R = FMath::Clamp(RadiusCm, 120.f, 780.f);
			DC->DecalSize = FVector(220.f, R, R);
			DC->SetVisibility(true, true);
		}
	}
}

void APripyatP6CombatManager::SpawnSmokePuff(const FVector& Loc, const FVector& Vel, float Sc0, float Sc1, float Dur, bool bIsDust)
{
	TArray<TWeakObjectPtr<AStaticMeshActor>>& Pool = bIsDust ? PoolDustQuads : PoolSmokeQuads;
	int32& Cursor = bIsDust ? CursorDust : CursorSmoke;
	if (Pool.Num() == 0) return;
	if (ActiveSmokes.Num() >= 22)
	{
		if (ActiveSmokes[0].Actor.IsValid()) SetPoolActorVisible(ActiveSmokes[0].Actor.Get(), false);
		ActiveSmokes.RemoveAt(0);
	}
	AStaticMeshActor* A = Pool[Cursor % Pool.Num()].Get();
	++Cursor;
	if (!A) return;
	for (int32 i = ActiveSmokes.Num() - 1; i >= 0; --i)
	{
		if (ActiveSmokes[i].Actor.Get() == A) ActiveSmokes.RemoveAt(i);
	}
	const FVector CamLoc = GetActiveCameraLoc();
	const float Spin0 = RandRange(0.f, 360.f);
	A->SetActorLocationAndRotation(Loc, FaceCamRot(Loc, CamLoc, Spin0));
	SetPoolActorVisible(A, true);
	if (UStaticMeshComponent* SMC = A->GetStaticMeshComponent())
	{
		SMC->SetWorldScale3D(FVector(1.f, Sc0, Sc0));
		const TArray<UMaterialInterface*>& Mats = bIsDust ? DustStageMats : SmokeStageMats;
		if (Mats.Num() > 0 && Mats[0]) SMC->SetMaterial(0, Mats[0]);
	}

	FActiveSmokePuff S;
	S.Actor = A;
	S.Duration = Dur;
	S.Loc = Loc;
	S.Vel = Vel;
	S.Scale0 = Sc0;
	S.Scale1 = Sc1;
	S.Spin = Spin0;
	S.VSpin = RandRange(-24.f, 24.f);
	S.bIsDust = bIsDust;
	ActiveSmokes.Add(S);
}

void APripyatP6CombatManager::SpawnShardBurst(const FVector& Loc, const FVector& Norm, float FloorZ, int32 Count)
{
	if (PoolShards.Num() == 0) return;
	for (int32 i = 0; i < Count; ++i)
	{
		if (ActiveShards.Num() >= 24)
		{
			if (ActiveShards[0].Actor.IsValid()) SetPoolActorVisible(ActiveShards[0].Actor.Get(), false);
			ActiveShards.RemoveAt(0);
		}
		AStaticMeshActor* A = PoolShards[CursorShard % PoolShards.Num()].Get();
		++CursorShard;
		if (!A) continue;
		const float Ang = RandRange(0.f, 2.f * PI);
		const float Spd = RandRange(450.f, 1100.f);
		FActiveShard Shd;
		Shd.Actor = A;
		Shd.Loc = Loc + Norm * 90.f + FVector(FMath::Cos(Ang) * 110.f, FMath::Sin(Ang) * 110.f, 20.f);
		Shd.Vel = FVector(Norm.X * Spd * 0.65f + FMath::Cos(Ang) * Spd * 0.55f, Norm.Y * Spd * 0.65f + FMath::Sin(Ang) * Spd * 0.55f, RandRange(280.f, 880.f));
		Shd.Rot = FRotator(RandRange(0.f, 360.f), RandRange(0.f, 360.f), RandRange(0.f, 360.f));
		Shd.SpinRate = FVector(RandRange(-420.f, 420.f), RandRange(-420.f, 420.f), RandRange(-420.f, 420.f));
		Shd.FloorZ = FloorZ + RandRange(14.f, 34.f);
		A->SetActorLocationAndRotation(Shd.Loc, Shd.Rot);
		SetPoolActorVisible(A, true);
		ActiveShards.Add(Shd);
	}
}

FString APripyatP6CombatManager::FindBuildingKeyForHit(AActor* HitAct, const FVector& HitLoc) const
{
	if (HitAct)
	{
		FString BK, Tr;
		int32 Wg = 1;
		if (ExtractBuildingTagInfo(HitAct, BK, Tr, Wg))
		{
			return BK;
		}
	}
	FString BestKey;
	float BestD = 520.f;
	for (const auto& Kv : Scenario.Buildings)
	{
		const FP6BuildingDesc& B = Kv.Value;
		const float Dx = FMath::Max3(B.BoxMin.X - HitLoc.X, 0.f, HitLoc.X - B.BoxMax.X);
		const float Dy = FMath::Max3(B.BoxMin.Y - HitLoc.Y, 0.f, HitLoc.Y - B.BoxMax.Y);
		const float D = FMath::Sqrt(Dx * Dx + Dy * Dy);
		if (D < BestD)
		{
			BestD = D;
			BestKey = Kv.Key;
		}
	}
	return BestKey;
}

APripyatP6CombatManager::FP6CompBreachState* APripyatP6CombatManager::EnsureCompBreachState(UStaticMeshComponent* Comp)
{
	if (!Comp || !IsValid(Comp)) return nullptr;
	if (FP6CompBreachState* Found = CompBreachStates.Find(Comp))
	{
		return Found->MIDs.Num() > 0 ? Found : nullptr;
	}
	FP6CompBreachState NewSt;
	const int32 NMat = Comp->GetNumMaterials();
	for (int32 i = 0; i < NMat; ++i)
	{
		UMaterialInterface* Orig = Comp->GetMaterial(i);
		UMaterialInstance* OrigMI = Cast<UMaterialInstance>(Orig);
		if (!Orig || !OrigMI) continue;
		UMaterial* RootM = Orig->GetMaterial();
		const FString RootNm = RootM ? RootM->GetName() : FString();
		UMaterialInterface* BreachMaster = nullptr;
		if (RootNm == TEXT("M_Master_Pri_Opaque_PBR") || RootNm == TEXT("M_Master_Pri_Opaque"))
		{
			BreachMaster = BreachOpaqueMat;
		}
		else if (RootNm == TEXT("M_Master_Pri_Masked_PBR") || RootNm == TEXT("M_Master_Pri_Masked"))
		{
			BreachMaster = BreachMaskedMat;
		}
		if (!BreachMaster) continue;
		if (UMaterialInstanceDynamic* MID = Comp->CreateAndSetMaterialInstanceDynamicFromMaterial(i, BreachMaster))
		{
			MID->CopyParameterOverrides(OrigMI);
			KeepAssetAlive(MID);
			NewSt.MIDs.Add(MID);
		}
	}
	CompBreachStates.Add(Comp, NewSt);
	FP6CompBreachState* Added = CompBreachStates.Find(Comp);
	return (Added && Added->MIDs.Num() > 0) ? Added : nullptr;
}

bool APripyatP6CombatManager::ApplyAptBoxToComp(UStaticMeshComponent* Comp, const FVector& Center, float YawRad, const FVector& HalfExt)
{
	FP6CompBreachState* St = EnsureCompBreachState(Comp);
	if (!St) return false;
	const int32 Slot = St->NextAptSlot % 5; // Keep slots 5, 6, 7 reserved for West / Mid / East section collapses
	St->NextAptSlot++;
	const FName PPos(*FString::Printf(TEXT("AptPos%d"), Slot));
	const FName PExt(*FString::Printf(TEXT("AptExt%d"), Slot));
	const FLinearColor VPos(Center.X, Center.Y, Center.Z, YawRad);
	const FLinearColor VExt(HalfExt.X, HalfExt.Y, HalfExt.Z, 1.f);
	for (UMaterialInstanceDynamic* MID : St->MIDs)
	{
		if (MID)
		{
			MID->SetVectorParameterValue(PPos, VPos);
			MID->SetVectorParameterValue(PExt, VExt);
		}
	}
	return true;
}

bool APripyatP6CombatManager::ApplyDirectAptSlotToComp(UStaticMeshComponent* Comp, int32 FixedSlot, const FVector& Center, float YawRad, const FVector& HalfExt)
{
	FP6CompBreachState* St = EnsureCompBreachState(Comp);
	if (!St) return false;
	const int32 Slot = FMath::Clamp(FixedSlot, 0, 7);
	const FName PPos(*FString::Printf(TEXT("AptPos%d"), Slot));
	const FName PExt(*FString::Printf(TEXT("AptExt%d"), Slot));
	const FLinearColor VPos(Center.X, Center.Y, Center.Z, YawRad);
	const FLinearColor VExt(HalfExt.X, HalfExt.Y, HalfExt.Z, 1.f);
	for (UMaterialInstanceDynamic* MID : St->MIDs)
	{
		if (MID)
		{
			MID->SetVectorParameterValue(PPos, VPos);
			MID->SetVectorParameterValue(PExt, VExt);
		}
	}
	return true;
}

bool APripyatP6CombatManager::ApplyHoleToComp(UStaticMeshComponent* Comp, const FVector4& HoleVec)
{
	FP6CompBreachState* St = EnsureCompBreachState(Comp);
	if (!St) return false;
	const int32 Slot = St->NextHoleSlot % 8;
	St->NextHoleSlot++;
	const FName PHole(*FString::Printf(TEXT("Hole%d"), Slot));
	const FLinearColor Col(HoleVec.X, HoleVec.Y, HoleVec.Z, HoleVec.W);
	for (UMaterialInstanceDynamic* MID : St->MIDs)
	{
		if (MID) MID->SetVectorParameterValue(PHole, Col);
	}
	return true;
}

void APripyatP6CombatManager::UncullWingInteriors(const FString& BKey, int32 Wing, float ZLo, float ZHi)
{
	const FString Key = FString::Printf(TEXT("%s_%d_%d"), *BKey, Wing, FMath::FloorToInt(ZLo / 300.f));
	if (UnculledWings.Contains(Key)) return;
	UnculledWings.Add(Key);

	if (TArray<FP6BldgCompRec>* List = BldgComps.Find(BKey))
	{
		for (FP6BldgCompRec& Rec : *List)
		{
			if (Rec.Tier == TEXT("core") && Rec.Wing == Wing && Rec.Comp.IsValid())
			{
				if ((Rec.Origin.Z + Rec.Extent.Z) >= (ZLo - 80.f) && (Rec.Origin.Z - Rec.Extent.Z) <= (ZHi + 80.f))
				{
					if (AActor* CompOwner = Rec.Comp->GetOwner())
					{
						CompOwner->SetActorHiddenInGame(false);
					}
					Rec.Comp->SetVisibility(true, true);
				}
			}
		}
	}
}

bool APripyatP6CombatManager::PointInOBB(const FP6KillOBB& OBB, const FVector& Pt)
{
	const FVector D = Pt - OBB.Center;
	if (FMath::Abs(D.Z) > OBB.HalfExt.Z) return false;
	const float Cs = FMath::Cos(OBB.YawRad);
	const float Sn = FMath::Sin(OBB.YawRad);
	const float Lx = D.X * Cs + D.Y * Sn;
	const float Ly = -D.X * Sn + D.Y * Cs;
	return FMath::Abs(Lx) <= OBB.HalfExt.X && FMath::Abs(Ly) <= OBB.HalfExt.Y;
}

bool APripyatP6CombatManager::IsPointInBreach(const FVector& Pt) const
{
	for (const FVector4& H : BreachedHoles)
	{
		const float D2 = FMath::Square(Pt.X - H.X) + FMath::Square(Pt.Y - H.Y);
		if (D2 < H.W * H.W && Pt.Z >= (H.Z - 15.f) && Pt.Z <= (H.Z + H.W * 2.55f))
		{
			return true;
		}
	}
	for (const FP6KillOBB& O : SixAptKillOBBs)
	{
		if (PointInOBB(O, Pt)) return true;
	}
	return false;
}

FString APripyatP6CombatManager::FindNearestBuildingKey(const FVector& WorldPt, float MaxDistCm) const
{
	FString BestKey;
	float BestD = MaxDistCm;
	for (const auto& Kv : Scenario.Buildings)
	{
		const FP6BuildingDesc& B = Kv.Value;
		const float Yr = FMath::DegreesToRadians(B.YawDeg);
		const float CosY = FMath::Cos(Yr);
		const float SinY = FMath::Sin(Yr);
		const bool bDiagWide = (B.bIsResidential && B.NumWings > 1 && FMath::Abs(SinY) > 0.25f && FMath::Abs(CosY) > 0.25f);
		float D = 0.f;
		if (bDiagWide)
		{
			const float Hx = 4332.f * FMath::Max(B.ScaleXYZ.X, 0.5f);
			const float Hy = 936.f * FMath::Max(B.ScaleXYZ.Y, 0.5f);
			const float DxW = WorldPt.X - B.CenterWorld.X;
			const float DyW = WorldPt.Y - B.CenterWorld.Y;
			const float Lx = DxW * CosY + DyW * SinY;
			const float Ly = -DxW * SinY + DyW * CosY;
			const float Dx = FMath::Max(0.f, FMath::Abs(Lx) - Hx);
			const float Dy = FMath::Max(0.f, FMath::Abs(Ly) - Hy);
			D = FMath::Sqrt(Dx * Dx + Dy * Dy);
		}
		else
		{
			const float Dx = FMath::Max3(B.BoxMin.X - WorldPt.X, 0.f, WorldPt.X - B.BoxMax.X);
			const float Dy = FMath::Max3(B.BoxMin.Y - WorldPt.Y, 0.f, WorldPt.Y - B.BoxMax.Y);
			D = FMath::Sqrt(Dx * Dx + Dy * Dy);
		}
		if (D < BestD)
		{
			BestD = D;
			BestKey = Kv.Key;
		}
	}
	return BestKey;
}

bool APripyatP6CombatManager::IsPointUnderRoofOrIndoors(const FVector& WorldPt, FString& OutBKey) const
{
	OutBKey.Reset();
	UWorld* W = GetWorldSafe();
	if (!W) return false;
	FCollisionQueryParams QP(SCENE_QUERY_STAT(P6IndoorRoofCheck), false);
	QP.AddIgnoredActors(WorldOnlyIgnoreActors);
	if (PlayerPawn.IsValid()) QP.AddIgnoredActor(PlayerPawn.Get());

	FHitResult Hit;
	FVector CurStart = WorldPt + FVector(0.f, 0.f, 115.f);
	const FVector End = WorldPt + FVector(0.f, 0.f, 3400.f);
	for (int32 Hop = 0; Hop < 4; ++Hop)
	{
		if (!W->LineTraceSingleByChannel(Hit, CurStart, End, ECC_Visibility, QP))
		{
			break;
		}
		AActor* HA = Hit.GetActor();
		const FString AN = HA ? HA->GetName() : FString();
		if (AN.Contains(TEXT("Tree")) || AN.Contains(TEXT("Bush")) || AN.Contains(TEXT("Foliage")) || AN.Contains(TEXT("Car")))
		{
			if (HA) QP.AddIgnoredActor(HA);
			CurStart = Hit.ImpactPoint + FVector(0.f, 0.f, 25.f);
			continue;
		}
		OutBKey = FindBuildingKeyForHit(HA, WorldPt);
		if (OutBKey.IsEmpty())
		{
			OutBKey = FindNearestBuildingKey(WorldPt, 1200.f);
		}
		return !OutBKey.IsEmpty();
	}
	return false;
}

void APripyatP6CombatManager::UncullBuildingInteriorsForKey(const FString& BKey)
{
	if (BKey.IsEmpty()) return;
	UncullAllComponentsForBuilding(BKey);
}

void APripyatP6CombatManager::UncullAllComponentsForBuilding(const FString& BKey)
{
	if (BKey.IsEmpty() || FullyUnculledBuildings.Contains(BKey)) return;
	FullyUnculledBuildings.Add(BKey);
	if (TArray<FP6BldgCompRec>* List = BldgComps.Find(BKey))
	{
		for (FP6BldgCompRec& Rec : *List)
		{
			if (Rec.Comp.IsValid())
			{
				if (AActor* CompOwner = Rec.Comp->GetOwner())
				{
					CompOwner->SetActorHiddenInGame(false);
				}
				Rec.Comp->SetVisibility(true, true);
			}
		}
	}
}

void APripyatP6CombatManager::EnsureDatasetDirReady()
{
	if (bDatasetDirInitialized) return;
	bDatasetDirInitialized = true;

	FString NormOut = DatasetOutDir;
	NormOut.ReplaceInline(TEXT("\\"), TEXT("/"));
	while (NormOut.EndsWith(TEXT("/"))) NormOut.LeftChopInline(1, false);
	DatasetOutDir = NormOut;
	FPlatformFileManager::Get().GetPlatformFile().CreateDirectoryTree(*DatasetOutDir);

	const FString ClassesPath = DatasetOutDir / TEXT("classes.txt");
	if (!FPaths::FileExists(ClassesPath))
	{
		const FString ClassesBody = TEXT("highrise_9\nwide_building\nkey_building\nwindow\nroom\nstaircase\nentrance\n");
		FFileHelper::SaveStringToFile(ClassesBody, *ClassesPath, FFileHelper::EEncodingOptions::ForceUTF8WithoutBOM);
	}

	TArray<FString> ExistingFiles;
	IFileManager::Get().FindFiles(ExistingFiles, *(DatasetOutDir / TEXT("rgb_*.*")), true, false);
	int32 MaxIdx = 0;
	int32 ImgCount = 0;
	for (const FString& Fn : ExistingFiles)
	{
		if (!Fn.EndsWith(TEXT(".png"), ESearchCase::IgnoreCase) && !Fn.EndsWith(TEXT(".jpg"), ESearchCase::IgnoreCase)) continue;
		++ImgCount;
		const FString Stem = FPaths::GetBaseFilename(Fn);
		if (Stem.StartsWith(TEXT("rgb_")))
		{
			const int32 Num = FCString::Atoi(*Stem.Mid(4));
			if (Num > MaxIdx) MaxIdx = Num;
		}
	}
	DatasetNextIndex = MaxIdx + 1;
	DatasetSavedCount = ImgCount;
}

void APripyatP6CombatManager::ToggleCaptureCombatPause()
{
	bCaptureCombatPaused = !bCaptureCombatPaused;
	if (bCaptureCombatPaused)
	{
		EnsureDatasetDirReady();
		FpvSys.StopAllDroneAudio();
		MothershipSys.StopDroneAudio();
		for (const auto& Kv : Scenario.Buildings)
		{
			UncullAllComponentsForBuilding(Kv.Key);
		}
		SetStatusBanner(TEXT("ПАУЗА БОЯ [P]: всё заморожено • [F8] Чистый скриншот • [V] Полёт FPV • [PgUp/PgDn] Этажи • [F9] След. дом"), 4.5f);
	}
	else
	{
		SetStatusBanner(TEXT("ПАУЗА СНЯТА [P]: бой продолжается"), 2.4f);
	}
}

FString APripyatP6CombatManager::DescribeBuildingAndFloorAt(const FVector& WorldLoc, FString& OutBKey, FString& OutBClass, int32& OutFloorIdx, bool& bOutIndoors) const
{
	OutBKey.Reset();
	OutBClass = TEXT("street");
	OutFloorIdx = 0;
	bOutIndoors = false;

	FString RoofBK;
	bOutIndoors = IsPointUnderRoofOrIndoors(WorldLoc, RoofBK);
	OutBKey = !RoofBK.IsEmpty() ? RoofBK : FindNearestBuildingKey(WorldLoc, 1800.f);
	if (OutBKey.IsEmpty())
	{
		return TEXT("Улица / двор Р6");
	}
	const FP6BuildingDesc* B = Scenario.Buildings.Find(OutBKey);
	if (!B)
	{
		OutBKey.Reset();
		return TEXT("Улица / двор Р6");
	}

	OutBClass = !B->bIsResidential
		? TEXT("key_building")
		: ((B->NumWings <= 1) ? TEXT("highrise_9") : TEXT("wide_building"));

	const bool bInsideFootprint =
		(WorldLoc.X >= B->BoxMin.X - 240.f && WorldLoc.X <= B->BoxMax.X + 240.f &&
		 WorldLoc.Y >= B->BoxMin.Y - 240.f && WorldLoc.Y <= B->BoxMax.Y + 240.f);
	const float Gz = FastGroundZ(B->CenterWorld.X, B->CenterWorld.Y);
	const float RelH = WorldLoc.Z - Gz;
	if (!bOutIndoors && !bInsideFootprint && RelH < 240.f)
	{
		OutFloorIdx = 0;
		return B->TitleRu;
	}

	const int32 EstMaxFloors = FMath::Clamp(FMath::RoundToInt((B->RoofZWorld - Gz) / 300.f), 1, 12);
	if (RelH >= (B->RoofZWorld - Gz - 95.f))
	{
		OutFloorIdx = FMath::Max(2, EstMaxFloors + 1);
	}
	else
	{
		OutFloorIdx = FMath::Clamp(1 + FMath::FloorToInt((RelH + 75.f) / 300.f), 1, EstMaxFloors);
	}
	return B->TitleRu;
}

void APripyatP6CombatManager::RequestDatasetCaptureFrame()
{
	if (!PendingDatasetShotPath.IsEmpty()) return;
	EnsureDatasetDirReady();

	FVector CamLoc = GetActiveCameraLoc();
	FRotator CamRot = FRotator::ZeroRotator;
	float FovDeg = 86.f;
	bool bFreeFly = false;
	if (PlayerPawn.IsValid())
	{
		PlayerPawn->SetSuppressWeaponView(true);
		PlayerPawn->GetCurrentCameraViewForCapture(CamLoc, CamRot, FovDeg);
		bFreeFly = PlayerPawn->IsDatasetFreeFly();
	}

	FString BKey, BClass;
	int32 FloorIdx = 0;
	bool bIndoors = false;
	const FString TitleRu = DescribeBuildingAndFloorAt(CamLoc, BKey, BClass, FloorIdx, bIndoors);
	const int32 ImgIdx = DatasetNextIndex++;
	const FString FileStem = FString::Printf(TEXT("rgb_%04d"), ImgIdx);
	PendingDatasetShotPath = DatasetOutDir / (FileStem + TEXT(".png"));
	PendingDatasetMetaJson = FString::Printf(
		TEXT("{\n  \"image\": \"%s.png\",\n  \"building_key\": \"%s\",\n  \"building_title_ru\": \"%s\",\n  \"building_class\": \"%s\",\n  \"floor_index\": %d,\n  \"indoors\": %s,\n  \"free_fly\": %s,\n  \"fov_deg\": %.2f,\n  \"cam_loc_cm\": [%.2f, %.2f, %.2f],\n  \"cam_rot_deg\": [%.2f, %.2f, %.2f]\n}\n"),
		*FileStem,
		*BKey,
		*TitleRu.Replace(TEXT("\""), TEXT("'")),
		*BClass,
		FloorIdx,
		bIndoors ? TEXT("true") : TEXT("false"),
		bFreeFly ? TEXT("true") : TEXT("false"),
		FovDeg,
		CamLoc.X, CamLoc.Y, CamLoc.Z,
		CamRot.Pitch, CamRot.Yaw, CamRot.Roll);

	DatasetCaptureHideFrames = 2;
	FScreenshotRequest::RequestScreenshot(false);
}

bool APripyatP6CombatManager::CycleDatasetTourBuilding(int32 Dir, FVector& OutDestLoc, float& OutDestYaw, FString& OutBannerRu)
{
	TArray<FString> KeyOrder;
	TArray<FString> BlueKeys, RedKeys, YellowKeys;
	for (const auto& Kv : Scenario.Buildings)
	{
		const FP6BuildingDesc& B = Kv.Value;
		if (!B.bIsResidential) BlueKeys.Add(Kv.Key);
		else if (B.NumWings <= 1) RedKeys.Add(Kv.Key);
		else YellowKeys.Add(Kv.Key);
	}
	BlueKeys.Sort();
	RedKeys.Sort();
	YellowKeys.Sort();
	KeyOrder.Append(BlueKeys);
	KeyOrder.Append(RedKeys);
	KeyOrder.Append(YellowKeys);
	if (KeyOrder.Num() == 0) return false;

	const int32 Step = (Dir >= 0) ? 1 : -1;
	DatasetTourCursor = (DatasetTourCursor + Step + KeyOrder.Num()) % KeyOrder.Num();
	const FString& PickKey = KeyOrder[DatasetTourCursor];
	const FP6BuildingDesc& B = Scenario.Buildings[PickKey];
	UncullAllComponentsForBuilding(PickKey);

	const float Yr = FMath::DegreesToRadians(B.YawDeg + 90.f);
	const FVector OutDir(FMath::Cos(Yr), FMath::Sin(Yr), 0.f);
	const float Span = FMath::Max(B.BoxMax.X - B.BoxMin.X, B.BoxMax.Y - B.BoxMin.Y) * 0.5f;
	const float Dist = FMath::Clamp(Span + 850.f, 1400.f, 5200.f);
	const float X = B.CenterWorld.X + OutDir.X * Dist;
	const float Y = B.CenterWorld.Y + OutDir.Y * Dist;
	OutDestLoc = FVector(X, Y, FastGroundZ(X, Y) + 8.f);
	OutDestYaw = FMath::RadiansToDegrees(FMath::Atan2(B.CenterWorld.Y - Y, B.CenterWorld.X - X));

	const FString CatTag = !B.bIsResidential
		? TEXT("СИНИЙ • ГЛАВНОЕ")
		: ((B.NumWings <= 1) ? TEXT("КРАСНЫЙ • 9-ЭТАЖКА") : TEXT("ЖЁЛТЫЙ • ШИРОКОЕ"));
	OutBannerRu = FString::Printf(TEXT("[%d/%d] [%s] %s — [V] Полёт FPV / [PgUp] Этаж / [F8] Скриншот"),
		DatasetTourCursor + 1, KeyOrder.Num(), *CatTag, *B.TitleRu);
	return true;
}

void APripyatP6CombatManager::GatherBuildingEntryPortals(const FString& BKey, const FVector& NearPt, TArray<FP6HunterPortal>& OutPortals) const
{
	OutPortals.Reset();
	const FP6BuildingDesc* B = Scenario.Buildings.Find(BKey);
	if (!B) return;

	auto AddPortalUnique = [&](const FP6HunterPortal& Cand)
	{
		for (const FP6HunterPortal& Ex : OutPortals)
		{
			if (FVector::DistSquared(Ex.ThresholdPt, Cand.ThresholdPt) < 300.f * 300.f)
			{
				return;
			}
		}
		OutPortals.Add(Cand);
	};

	auto ComputePerpOut2D = [&](const FVector& Pt) -> FVector
	{
		const float YawRad = FMath::DegreesToRadians(B->YawDeg);
		const FVector Fwd(FMath::Cos(YawRad), FMath::Sin(YawRad), 0.f);
		const FVector Right(-Fwd.Y, Fwd.X, 0.f);
		const FVector Rel = Pt - B->CenterWorld;
		const float Lx = FVector::DotProduct(Rel, Fwd);
		const float Ly = FVector::DotProduct(Rel, Right);
		const float Hx = FMath::Max(250.f, (B->BoxMax.X - B->BoxMin.X) * 0.5f);
		const float Hy = FMath::Max(250.f, (B->BoxMax.Y - B->BoxMin.Y) * 0.5f);
		FVector Out = (FMath::Abs(Lx) / Hx >= FMath::Abs(Ly) / Hy)
			? (Fwd * ((Lx >= 0.f) ? 1.f : -1.f))
			: (Right * ((Ly >= 0.f) ? 1.f : -1.f));
		return Out.GetSafeNormal();
	};

	// 1) Runtime blown breaches on walls / 6-apartment breach OBBs
	for (const FVector4& H : BreachedHoles)
	{
		if (H.X < B->BoxMin.X - 450.f || H.X > B->BoxMax.X + 450.f ||
			H.Y < B->BoxMin.Y - 450.f || H.Y > B->BoxMax.Y + 450.f)
		{
			continue;
		}
		const FVector Out2D = ComputePerpOut2D(FVector(H.X, H.Y, H.Z));
		const FVector Thresh(H.X, H.Y, H.Z + 95.f);
		AddPortalUnique({BKey, Thresh + Out2D * 680.f, Thresh + Out2D * 65.f, Thresh - Out2D * 260.f, FVector2D(Out2D.X, Out2D.Y), true});
	}
	for (const FP6KillOBB& O : SixAptKillOBBs)
	{
		if (O.BKey != BKey) continue;
		const FVector Out2D = ComputePerpOut2D(O.Center);
		const float Z = FMath::Clamp(NearPt.Z + 115.f, O.Center.Z - O.HalfExt.Z + 120.f, O.Center.Z + O.HalfExt.Z - 120.f);
		const FVector Thresh(O.Center.X, O.Center.Y, Z);
		AddPortalUnique({BKey, Thresh + Out2D * 680.f, Thresh + Out2D * 65.f, Thresh - Out2D * 260.f, FVector2D(Out2D.X, Out2D.Y), true});
	}

	// 2) Precomputed building windows & ground entries from TacticalSlots
	for (const FP6TacticalSlot& S : Scenario.TacticalSlots)
	{
		if (S.BKey != BKey) continue;
		if (S.Surface == TEXT("window"))
		{
			FVector OutN(S.Normal2D.X, S.Normal2D.Y, 0.f);
			if (!OutN.Normalize()) OutN = FVector(1.f, 0.f, 0.f);
			const FVector WinPt = S.Loc + FVector(0.f, 0.f, 78.f);
			AddPortalUnique({BKey, WinPt + OutN * 720.f, WinPt + OutN * 75.f, WinPt - OutN * 260.f, FVector2D(OutN.X, OutN.Y), false});
		}
		if (!S.EntryLoc.IsNearlyZero())
		{
			FVector OutN(S.EntryLoc.X - B->CenterWorld.X, S.EntryLoc.Y - B->CenterWorld.Y, 0.f);
			if (!OutN.Normalize()) OutN = FVector(1.f, 0.f, 0.f);
			const FVector DoorPt(S.EntryLoc.X, S.EntryLoc.Y, FastGroundZ(S.EntryLoc.X, S.EntryLoc.Y) + 125.f);
			AddPortalUnique({BKey, DoorPt + OutN * 680.f, DoorPt + OutN * 65.f, DoorPt - OutN * 260.f, FVector2D(OutN.X, OutN.Y), false});
		}
	}

	// 3) Dynamic horizontal ray-probed openings around NearPt (if inside BKey) or building ground core
	if (UWorld* W = GetWorldSafe())
	{
		FCollisionQueryParams QP(SCENE_QUERY_STAT(P6PortalProbe), false);
		QP.AddIgnoredActors(WorldOnlyIgnoreActors);
		if (PlayerPawn.IsValid()) QP.AddIgnoredActor(PlayerPawn.Get());

		FString NearBK;
		const bool bNearIndoors = IsPointUnderRoofOrIndoors(NearPt, NearBK) && (NearBK == BKey);
		const FVector ProbeCore = bNearIndoors
			? (NearPt + FVector(0.f, 0.f, 115.f))
			: FVector(B->CenterWorld.X, B->CenterWorld.Y, FastGroundZ(B->CenterWorld.X, B->CenterWorld.Y) + 125.f);

		for (int32 Az = 0; Az < 360; Az += 45)
		{
			const float Rad = FMath::DegreesToRadians(static_cast<float>(Az));
			const FVector Dir2D(FMath::Cos(Rad), FMath::Sin(Rad), 0.f);
			const FVector ProbeOut = ProbeCore + Dir2D * 1850.f;
			const FVector ProbeIn = ProbeCore + Dir2D * 120.f;
			FHitResult Hit;
			if (!W->LineTraceSingleByChannel(Hit, ProbeOut, ProbeIn, ECC_Visibility, QP))
			{
				const FVector Thresh = ProbeCore + Dir2D * 440.f;
				AddPortalUnique({BKey, ProbeOut, Thresh, ProbeIn, FVector2D(Dir2D.X, Dir2D.Y), false});
			}
		}
	}

	OutPortals.Sort([&NearPt](const FP6HunterPortal& A, const FP6HunterPortal& BPortal)
	{
		auto Cost = [&NearPt](const FP6HunterPortal& P) -> float
		{
			const float D2D = FVector2D::Distance(FVector2D(P.ThresholdPt.X, P.ThresholdPt.Y), FVector2D(NearPt.X, NearPt.Y));
			const float Dz = FMath::Abs(P.ThresholdPt.Z - (NearPt.Z + 110.f)) * 2.2f;
			return D2D + Dz - (P.bIsBreach ? 900.f : 0.f);
		};
		return Cost(A) < Cost(BPortal);
	});
}


FString APripyatP6CombatManager::GetSectionNameRu(int32 SecIdx)
{
	if (SecIdx == 0) return TEXT("ЗАПАД");
	if (SecIdx == 1) return TEXT("СЕРЕДИНА");
	return TEXT("ВОСТОК");
}

void APripyatP6CombatManager::BuildWideBuildingSections()
{
	WideBldgs.Reset();
	CollapsedWideSections.Reset();
	ActiveSeamScars.Reset();
	ActiveSectionCollapses.Reset();
	CollapsedSectionCount = 0;

	for (const auto& Kv : Scenario.Buildings)
	{
		const FString& BKey = Kv.Key;
		const FP6BuildingDesc& BDesc = Kv.Value;
		const bool bIsWide = (BDesc.bIsResidential && BDesc.NumWings >= 2) || (BKey == TEXT("svetlyachok"));
		if (!bIsWide)
		{
			continue;
		}

		FP6WideBldgGeom G;
		G.BKey = BKey;
		G.CenterXY = FVector2D(BDesc.CenterWorld.X, BDesc.CenterWorld.Y);
		G.YawRad = FMath::DegreesToRadians(BDesc.YawDeg);
		G.GroundZ = FastGroundZ(G.CenterXY.X, G.CenterXY.Y);
		G.TopWorldZ = BDesc.RoofZWorld + 220.f;

		auto MeasureLocalBounds = [&](float InYawRad, float& OutMinX, float& OutMaxX, float& OutMinY, float& OutMaxY, float& OutMaxZ)
		{
			OutMinX = 1e9f; OutMaxX = -1e9f;
			OutMinY = 1e9f; OutMaxY = -1e9f;
			OutMaxZ = BDesc.RoofZWorld;
			const float Cs = FMath::Cos(InYawRad);
			const float Sn = FMath::Sin(InYawRad);
			int32 UsedComps = 0;
			if (const TArray<FP6BldgCompRec>* List = BldgComps.Find(BKey))
			{
				for (const FP6BldgCompRec& Rec : *List)
				{
					if (!Rec.Comp.IsValid() || Rec.Tier == TEXT("roof_foliage"))
					{
						continue;
					}
					++UsedComps;
					OutMaxZ = FMath::Max(OutMaxZ, Rec.Origin.Z + Rec.Extent.Z);
					for (int32 Sx = -1; Sx <= 1; Sx += 2)
					{
						for (int32 Sy = -1; Sy <= 1; Sy += 2)
						{
							const float Wx = Rec.Origin.X + Sx * Rec.Extent.X;
							const float Wy = Rec.Origin.Y + Sy * Rec.Extent.Y;
							const float Dx = Wx - G.CenterXY.X;
							const float Dy = Wy - G.CenterXY.Y;
							const float Lx = Dx * Cs + Dy * Sn;
							const float Ly = -Dx * Sn + Dy * Cs;
							OutMinX = FMath::Min(OutMinX, Lx);
							OutMaxX = FMath::Max(OutMaxX, Lx);
							OutMinY = FMath::Min(OutMinY, Ly);
							OutMaxY = FMath::Max(OutMaxY, Ly);
						}
					}
				}
			}
			if (UsedComps == 0 || OutMaxX <= OutMinX)
			{
				OutMinX = -0.5f * (BDesc.BoxMax.X - BDesc.BoxMin.X);
				OutMaxX = 0.5f * (BDesc.BoxMax.X - BDesc.BoxMin.X);
				OutMinY = -0.5f * (BDesc.BoxMax.Y - BDesc.BoxMin.Y);
				OutMaxY = 0.5f * (BDesc.BoxMax.Y - BDesc.BoxMin.Y);
			}
		};

		MeasureLocalBounds(G.YawRad, G.MinLx, G.MaxLx, G.MinLy, G.MaxLy, G.TopWorldZ);
		if ((G.MaxLy - G.MinLy) > (G.MaxLx - G.MinLx) + 200.f)
		{
			G.YawRad += PI * 0.5f;
			MeasureLocalBounds(G.YawRad, G.MinLx, G.MaxLx, G.MinLy, G.MaxLy, G.TopWorldZ);
		}

		// Order slices 0 and 2 so SecIdx=0 is always West (smaller World X) and SecIdx=2 is East (larger World X)
		const float CsF = FMath::Cos(G.YawRad);
		const float SnF = FMath::Sin(G.YawRad);
		const float ThirdL = (G.MaxLx - G.MinLx) / 3.f;
		const float RawMid0X = G.CenterXY.X + (G.MinLx + 0.5f * ThirdL) * CsF;
		const float RawMid2X = G.CenterXY.X + (G.MaxLx - 0.5f * ThirdL) * CsF;
		G.bFlipWestEast = (RawMid2X < RawMid0X);
		(void)SnF;

		WideBldgs.Add(BKey, G);
	}
}

void APripyatP6CombatManager::GetWideSectionBoundsLocal(const FP6WideBldgGeom& G, int32 SecIdx, float& OutLx0, float& OutLx1) const
{
	const float Span = G.MaxLx - G.MinLx;
	const float Third = Span / 3.f;
	int32 RawIdx = FMath::Clamp(SecIdx, 0, 2);
	if (G.bFlipWestEast)
	{
		RawIdx = 2 - RawIdx;
	}
	OutLx0 = G.MinLx + static_cast<float>(RawIdx) * Third;
	OutLx1 = G.MinLx + static_cast<float>(RawIdx + 1) * Third;
}

bool APripyatP6CombatManager::ClassifyWideBuildingSection(const FVector& WorldPt, float PadCm, FString& OutBKey, int32& OutSecIdx, const FString* HintBKey) const
{
	if (HintBKey && !HintBKey->IsEmpty())
	{
		if (const FP6WideBldgGeom* G = WideBldgs.Find(*HintBKey))
		{
			const float Cs = FMath::Cos(G->YawRad);
			const float Sn = FMath::Sin(G->YawRad);
			const float Dx = WorldPt.X - G->CenterXY.X;
			const float Dy = WorldPt.Y - G->CenterXY.Y;
			const float Lx = Dx * Cs + Dy * Sn;
			const float Ly = -Dx * Sn + Dy * Cs;
			if (Lx >= (G->MinLx - PadCm) && Lx <= (G->MaxLx + PadCm) && Ly >= (G->MinLy - PadCm) && Ly <= (G->MaxLy + PadCm))
			{
				const float Span = FMath::Max(1.f, G->MaxLx - G->MinLx);
				int32 RawIdx = FMath::Clamp(FMath::FloorToInt(((Lx - G->MinLx) / Span) * 3.f), 0, 2);
				OutBKey = G->BKey;
				OutSecIdx = G->bFlipWestEast ? (2 - RawIdx) : RawIdx;
				return true;
			}
		}
	}

	float BestDist2 = 1e18f;
	bool bFound = false;
	for (const auto& Kv : WideBldgs)
	{
		const FP6WideBldgGeom& G = Kv.Value;
		const float Cs = FMath::Cos(G.YawRad);
		const float Sn = FMath::Sin(G.YawRad);
		const float Dx = WorldPt.X - G.CenterXY.X;
		const float Dy = WorldPt.Y - G.CenterXY.Y;
		const float Lx = Dx * Cs + Dy * Sn;
		const float Ly = -Dx * Sn + Dy * Cs;
		if (Lx >= (G.MinLx - PadCm) && Lx <= (G.MaxLx + PadCm) && Ly >= (G.MinLy - PadCm) && Ly <= (G.MaxLy + PadCm))
		{
			const float D2 = Dx * Dx + Dy * Dy;
			if (D2 < BestDist2)
			{
				BestDist2 = D2;
				const float Span = FMath::Max(1.f, G.MaxLx - G.MinLx);
				const int32 RawIdx = FMath::Clamp(FMath::FloorToInt(((Lx - G.MinLx) / Span) * 3.f), 0, 2);
				OutBKey = G.BKey;
				OutSecIdx = G.bFlipWestEast ? (2 - RawIdx) : RawIdx;
				bFound = true;
			}
		}
	}
	return bFound;
}

void APripyatP6CombatManager::ClearOvergrowthInBox(const FVector& BoxCenter, const FVector& BoxHalfExt, float YawRad)
{
	if (OvergrowthHISMs.Num() == 0) return;
	const float Cs = FMath::Cos(YawRad);
	const float Sn = FMath::Sin(YawRad);
	const float ZLo = BoxCenter.Z - BoxHalfExt.Z;

	for (TWeakObjectPtr<UHierarchicalInstancedStaticMeshComponent>& HW : OvergrowthHISMs)
	{
		UHierarchicalInstancedStaticMeshComponent* HC = HW.Get();
		if (!HC || !IsValid(HC)) continue;
		const int32 N = HC->GetInstanceCount();
		bool bDirty = false;
		for (int32 i = 0; i < N; ++i)
		{
			FTransform Tr;
			if (!HC->GetInstanceTransform(i, Tr, true)) continue;
			if (Tr.GetScale3D().IsNearlyZero()) continue;
			const FVector Loc = Tr.GetLocation();
			if (Loc.Z <= ZLo || Loc.Z > (BoxCenter.Z + BoxHalfExt.Z)) continue;
			const FVector D = Loc - BoxCenter;
			const float Lx = D.X * Cs + D.Y * Sn;
			const float Ly = -D.X * Sn + D.Y * Cs;
			if (FMath::Abs(Lx) <= BoxHalfExt.X && FMath::Abs(Ly) <= BoxHalfExt.Y)
			{
				Tr.SetScale3D(FVector::ZeroVector);
				HC->UpdateInstanceTransform(i, Tr, true, false, true);
				bDirty = true;
			}
		}
		if (bDirty)
		{
			HC->MarkRenderStateDirty();
		}
	}

	for (FP6FoliageCanopyNode& Node : CanopyNodes)
	{
		if (Node.CanopyCenter.Z <= ZLo || Node.RootLoc.Z > (BoxCenter.Z + BoxHalfExt.Z)) continue;
		const FVector D = Node.CanopyCenter - BoxCenter;
		const float Lx = D.X * Cs + D.Y * Sn;
		const float Ly = -D.X * Sn + D.Y * Cs;
		if (FMath::Abs(Lx) <= BoxHalfExt.X && FMath::Abs(Ly) <= BoxHalfExt.Y)
		{
			Node.bHasLeaves = false;
			Node.RadiusCm = 0.f;
		}
	}
}

void APripyatP6CombatManager::IndexP6FoliageCanopies()
{
	CanopyNodes.Reset();
	UWorld* W = GetWorld();

	// 1. Index runtime HISM overgrowth instances (birches, pines, shrubs)
	for (const TWeakObjectPtr<UHierarchicalInstancedStaticMeshComponent>& HCPtr : OvergrowthHISMs)
	{
		UHierarchicalInstancedStaticMeshComponent* HC = HCPtr.Get();
		if (!HC) continue;
		const FString Nm = HC->GetName();
		if (Nm.Contains(TEXT("Grass"))) continue;

		const bool bIsPine = Nm.Contains(TEXT("Pine"));
		const bool bIsShrub = Nm.Contains(TEXT("Shrub"));
		const bool bHasLeaves = !bIsPine;
		const float CrownH = bIsShrub ? 95.f : 310.f;
		const float BaseR = bIsShrub ? 110.f : 140.f;

		const int32 Count = HC->GetInstanceCount();
		for (int32 i = 0; i < Count; ++i)
		{
			FTransform Tr;
			if (!HC->GetInstanceTransform(i, Tr, true)) continue;
			const float Sc = FMath::Max(0.f, Tr.GetScale3D().Z);
			if (Sc < 0.05f) continue;

			FP6FoliageCanopyNode N;
			N.RootLoc = Tr.GetLocation();
			N.CanopyCenter = N.RootLoc + FVector(0.f, 0.f, CrownH * Sc);
			N.RadiusCm = BaseR * Sc;
			N.bHasLeaves = bHasLeaves;
			CanopyNodes.Add(N);
		}
	}

	// 2. Index existing S.T.A.L.K.E.R. baked Pripyat_Trees_S* sector trees in P6 (if AllowCPUAccess enabled)
	struct FCellAcc
	{
		FVector SumPos = FVector::ZeroVector;
		int32 TotalPts = 0;
		float MinZ = 1e9f;
		float MaxZ = -1e9f;
		int32 LeafyPts = 0;
		int32 BarePts = 0;
	};
	for (const TWeakObjectPtr<AActor>& ActPtr : P6TreeActors)
	{
		AActor* Act = ActPtr.Get();
		if (!Act || !W) continue;
		TInlineComponentArray<UStaticMeshComponent*> Comps(Act);
		for (UStaticMeshComponent* SMC : Comps)
		{
			if (!SMC) continue;
			UStaticMesh* SM = SMC->GetStaticMesh();
			if (!SM || !SM->bAllowCPUAccess || !SM->GetRenderData() || SM->GetRenderData()->LODResources.Num() == 0) continue;
			const FBoxSphereBounds Bnd = SMC->Bounds;
			if (Bnd.Origin.X + Bnd.BoxExtent.X < GridX0 - 3000.f || Bnd.Origin.X - Bnd.BoxExtent.X > GridX1 + 3000.f ||
				Bnd.Origin.Y + Bnd.BoxExtent.Y < GridY0 - 3000.f || Bnd.Origin.Y - Bnd.BoxExtent.Y > GridY1 + 3000.f)
			{
				continue;
			}

			const FStaticMeshLODResources& LOD = SM->GetRenderData()->LODResources[0];
			const FPositionVertexBuffer& PosVB = LOD.VertexBuffers.PositionVertexBuffer;
			const uint32 NumV = PosVB.GetNumVertices();
			if (NumV == 0) continue;
			const FIndexArrayView IdxView = LOD.IndexBuffer.GetArrayView();
			const FTransform Wtf = SMC->GetComponentTransform();

			TMap<FIntPoint, FCellAcc> Cells;
			for (int32 sIdx = 0; sIdx < LOD.Sections.Num(); ++sIdx)
			{
				const FStaticMeshSection& Sect = LOD.Sections[sIdx];
				UMaterialInterface* MatI = SMC->GetMaterial(Sect.MaterialIndex);
				const FString MNm = MatI ? MatI->GetName().ToLower() : TEXT("");
				if (MNm.Contains(TEXT("bark")) || MNm.Contains(TEXT("opa"))) continue;
				const bool bSectionLeafy = !MNm.Contains(TEXT("sux")) && !MNm.Contains(TEXT("sosna")) && !MNm.Contains(TEXT("elka"));

				if (IdxView.Num() > 0 && Sect.NumTriangles > 0)
				{
					const uint32 TriCount = Sect.NumTriangles;
					const uint32 Stride = (TriCount > 40000) ? 6 : 3;
					for (uint32 k = 0; k + 2 < TriCount * 3; k += Stride)
					{
						const uint32 VIdx = IdxView[Sect.FirstIndex + k];
						if (VIdx >= NumV) continue;
						const FVector WP = Wtf.TransformPosition(PosVB.VertexPosition(VIdx));
						if (WP.X < GridX0 - 2500.f || WP.X > GridX1 + 2500.f || WP.Y < GridY0 - 2500.f || WP.Y > GridY1 + 2500.f) continue;
						const float Gz = FastGroundZ(WP.X, WP.Y);
						if (WP.Z <= Gz + 150.f) continue;

						const FIntPoint Key(FMath::FloorToInt(WP.X / 450.f), FMath::FloorToInt(WP.Y / 450.f));
						FCellAcc& Cell = Cells.FindOrAdd(Key);
						Cell.SumPos += WP;
						Cell.TotalPts++;
						Cell.MinZ = FMath::Min(Cell.MinZ, WP.Z);
						Cell.MaxZ = FMath::Max(Cell.MaxZ, WP.Z);
						if (bSectionLeafy) Cell.LeafyPts++;
						else Cell.BarePts++;
					}
				}
				else
				{
					for (uint32 VIdx = Sect.MinVertexIndex; VIdx <= Sect.MaxVertexIndex && VIdx < NumV; VIdx += 3)
					{
						const FVector WP = Wtf.TransformPosition(PosVB.VertexPosition(VIdx));
						if (WP.X < GridX0 - 2500.f || WP.X > GridX1 + 2500.f || WP.Y < GridY0 - 2500.f || WP.Y > GridY1 + 2500.f) continue;
						const float Gz = FastGroundZ(WP.X, WP.Y);
						if (WP.Z <= Gz + 150.f) continue;

						const FIntPoint Key(FMath::FloorToInt(WP.X / 450.f), FMath::FloorToInt(WP.Y / 450.f));
						FCellAcc& Cell = Cells.FindOrAdd(Key);
						Cell.SumPos += WP;
						Cell.TotalPts++;
						Cell.MinZ = FMath::Min(Cell.MinZ, WP.Z);
						Cell.MaxZ = FMath::Max(Cell.MaxZ, WP.Z);
						if (bSectionLeafy) Cell.LeafyPts++;
						else Cell.BarePts++;
					}
				}
			}

			for (const auto& Kv : Cells)
			{
				const FCellAcc& C = Kv.Value;
				if (C.TotalPts < 3) continue;
				const FVector Ctr = C.SumPos / static_cast<float>(C.TotalPts);
				FP6FoliageCanopyNode Node;
				Node.RootLoc = FVector(Ctr.X, Ctr.Y, FastGroundZ(Ctr.X, Ctr.Y));
				Node.CanopyCenter = FVector(Ctr.X, Ctr.Y, 0.5f * (C.MinZ + C.MaxZ));
				Node.RadiusCm = 240.f;
				Node.bHasLeaves = (C.LeafyPts > C.BarePts * 0.25f);
				CanopyNodes.Add(Node);
			}
		}
	}
}

void APripyatP6CombatManager::TriggerFoliageBlastWave(const FVector& ImpLoc, float FloorZ, int32 SalvoShells)
{
	UWorld* W = GetWorld();
	const float Power = (SalvoShells >= 5) ? 1.35f : ((SalvoShells > 2) ? 1.15f : 0.95f);
	const int32 Slot = BlastSlotCursor % 4;
	++BlastSlotCursor;
	LastBlastWaveT = SimTime;

	BlastSlots[Slot] = FVector4(ImpLoc.X, ImpLoc.Y, ImpLoc.Z, SimTime);
	if (Slot == 0) BlastPowerVec.X = Power;
	else if (Slot == 1) BlastPowerVec.Y = Power;
	else if (Slot == 2) BlastPowerVec.Z = Power;
	else BlastPowerVec.W = Power;

	if (W && BlastWaveMPC)
	{
		static const FName SlotNames[4] = { TEXT("Blast0"), TEXT("Blast1"), TEXT("Blast2"), TEXT("Blast3") };
		UKismetMaterialLibrary::SetScalarParameterValue(W, BlastWaveMPC, TEXT("BlastTime"), SimTime);
		UKismetMaterialLibrary::SetVectorParameterValue(W, BlastWaveMPC, SlotNames[Slot], FLinearColor(ImpLoc.X, ImpLoc.Y, ImpLoc.Z, SimTime));
		UKismetMaterialLibrary::SetVectorParameterValue(W, BlastWaveMPC, TEXT("BlastPowers"), FLinearColor(BlastPowerVec.X, BlastPowerVec.Y, BlastPowerVec.Z, BlastPowerVec.W));
	}

	const float MaxVertReachCm = 2800.f;
	for (const FP6FoliageCanopyNode& Node : CanopyNodes)
	{
		if (Node.RadiusCm <= 1.f) continue;
		const float MaxHorizRadCm = 1500.f + Node.RadiusCm * 0.45f;
		const float Dist2DCm = FVector::Dist2D(ImpLoc, Node.CanopyCenter);
		const FVector ClosestPt = FMath::ClosestPointOnSegment(ImpLoc, Node.RootLoc, Node.CanopyCenter);
		const float DzCm = FMath::Abs(ImpLoc.Z - ClosestPt.Z);
		if (Dist2DCm > MaxHorizRadCm || DzCm > MaxVertReachCm) continue;

		++TreeShakeEventsCount;
		if (!Node.bHasLeaves) continue;

		const float Prox = FMath::Clamp(1.f - Dist2DCm / FMath::Max(100.f, MaxHorizRadCm), 0.25f, 1.0f);
		const bool bBigTree = (Node.RadiusCm >= 165.f);
		const int32 SpawnN = bBigTree
			? FMath::Clamp(FMath::RoundToInt(18.f + 18.f * Prox), 14, 36)
			: FMath::Clamp(FMath::RoundToInt(8.f + 10.f * Prox), 6, 18);
		FVector Away = (Node.CanopyCenter - ImpLoc);
		Away.Z = 0.f;
		if (!Away.Normalize()) Away = FVector(1.f, 0.f, 0.f);

		const float LandZ = (Node.RootLoc.Z > 450.f) ? (Node.RootLoc.Z + 3.0f) : (FastGroundZ(Node.CanopyCenter.X, Node.CanopyCenter.Y) + 3.0f);
		for (int32 k = 0; k < SpawnN; ++k)
		{
			if (ActiveFallingLeaves.Num() >= 960)
			{
				ActiveFallingLeaves.RemoveAt(0);
			}
			const float Ang = RandRange(0.f, 2.f * PI);
			const float ROff = RandRange(0.15f, 0.95f) * Node.RadiusCm;
			FFallingLeafCluster Lf;
			Lf.Pos = Node.CanopyCenter + FVector(FMath::Cos(Ang) * ROff, FMath::Sin(Ang) * ROff, RandRange(-0.45f, 0.55f) * Node.RadiusCm);
			const float PushSpd = RandRange(210.f, 520.f) * Prox;
			Lf.Vel = Away * PushSpd + FVector(RandRange(-110.f, 110.f), RandRange(-110.f, 110.f), RandRange(35.f, 185.f) * Prox);
			Lf.Rot = FRotator(RandRange(-24.f, 24.f), RandRange(0.f, 360.f), RandRange(-24.f, 24.f));
			Lf.SpinVel = FVector(RandRange(-180.f, 180.f), RandRange(-210.f, 210.f), RandRange(-155.f, 155.f));
			Lf.Scale = RandRange(1.05f, 1.72f);
			Lf.GroundZ = LandZ;
			Lf.Phase = RandRange(0.f, 2.f * PI);
			Lf.Age = 0.f;
			ActiveFallingLeaves.Add(Lf);
		}
	}
}

void APripyatP6CombatManager::TickFallingLeaves(float Dt)
{
	if (ActiveFallingLeaves.Num() == 0)
	{
		if (FallingLeavesHISM && FallingLeavesHISM->GetInstanceCount() > 0)
		{
			FallingLeavesHISM->ClearInstances();
		}
		return;
	}

	bool bGroundAdded = false;
	TArray<FTransform> AirTransforms;
	AirTransforms.Reserve(ActiveFallingLeaves.Num());

	for (int32 i = ActiveFallingLeaves.Num() - 1; i >= 0; --i)
	{
		FFallingLeafCluster& Lf = ActiveFallingLeaves[i];
		Lf.Age += Dt;
		Lf.Vel.Z = FMath::FInterpTo(Lf.Vel.Z, -125.f, Dt, 2.0f);
		Lf.Vel.X = FMath::FInterpTo(Lf.Vel.X, FMath::Sin(Lf.Age * 4.4f + Lf.Phase) * 155.f, Dt, 2.1f);
		Lf.Vel.Y = FMath::FInterpTo(Lf.Vel.Y, FMath::Cos(Lf.Age * 3.8f + Lf.Phase) * 155.f, Dt, 2.1f);
		Lf.Pos += Lf.Vel * Dt;
		Lf.Rot.Pitch += Lf.SpinVel.X * Dt;
		Lf.Rot.Yaw += Lf.SpinVel.Y * Dt;
		Lf.Rot.Roll += Lf.SpinVel.Z * Dt;

		if (Lf.Pos.Z <= Lf.GroundZ || Lf.Age > 8.5f)
		{
			const float FinalZ = FMath::Max(Lf.GroundZ, FastGroundZ(Lf.Pos.X, Lf.Pos.Y) + 3.0f);
			const FTransform RestTr(
				FRotator(RandRange(-6.f, 6.f), Lf.Rot.Yaw, RandRange(-6.f, 6.f)),
				FVector(Lf.Pos.X, Lf.Pos.Y, (Lf.GroundZ > 450.f) ? Lf.GroundZ : FinalZ),
				FVector(Lf.Scale * 1.25f, Lf.Scale * 1.25f, Lf.Scale));
			if (GroundLeavesHISM)
			{
				if (GroundLeavesHISM->GetInstanceCount() < 3200)
				{
					GroundLeavesHISM->AddInstance(RestTr);
				}
				else
				{
					GroundLeavesHISM->UpdateInstanceTransform(GroundLeafCursor % 3200, RestTr, true, false, true);
				}
				++GroundLeafCursor;
				++FallenLeavesOnGroundCount;
				bGroundAdded = true;
			}
			ActiveFallingLeaves.RemoveAt(i);
			continue;
		}
		AirTransforms.Add(FTransform(Lf.Rot, Lf.Pos, FVector(Lf.Scale)));
	}

	if (FallingLeavesHISM)
	{
		FallingLeavesHISM->ClearInstances();
		if (AirTransforms.Num() > 0)
		{
			FallingLeavesHISM->AddInstances(AirTransforms, false);
		}
	}
	if (bGroundAdded && GroundLeavesHISM)
	{
		GroundLeavesHISM->MarkRenderStateDirty();
	}
}

void APripyatP6CombatManager::TriggerWideSectionCollapse(const FString& BKey, int32 SecIdx, int32 MissionId)
{
	const FP6WideBldgGeom* GPtr = WideBldgs.Find(BKey);
	if (!GPtr) return;
	const FP6WideBldgGeom& G = *GPtr;

	const FString SecKey = FString::Printf(TEXT("%s:%d"), *BKey, SecIdx);
	if (CollapsedWideSections.Contains(SecKey)) return;
	CollapsedWideSections.Add(SecKey);
	++CollapsedSectionCount;

	float Lx0 = 0.f, Lx1 = 0.f;
	GetWideSectionBoundsLocal(G, SecIdx, Lx0, Lx1);
	const float MidLx = 0.5f * (Lx0 + Lx1);
	const float MidLy = 0.5f * (G.MinLy + G.MaxLy);
	const float HalfLenX = 0.5f * (Lx1 - Lx0) + 35.f;
	const float HalfDepY = 0.5f * (G.MaxLy - G.MinLy) + 120.f;

	const float Cs = FMath::Cos(G.YawRad);
	const float Sn = FMath::Sin(G.YawRad);
	const float SecWx = G.CenterXY.X + MidLx * Cs - MidLy * Sn;
	const float SecWy = G.CenterXY.Y + MidLx * Sn + MidLy * Cs;
	const FVector SecGroundPt(SecWx, SecWy, G.GroundZ);

	// Uncull all interior cores of this building so adjacent intact sections expose rooms & corridors instead of hollow air
	const FP6BuildingDesc* BDesc = Scenario.Buildings.Find(BKey);
	if (TArray<FP6BldgCompRec>* CoreCompList = BldgComps.Find(BKey))
	{
		for (FP6BldgCompRec& Rec : *CoreCompList)
		{
			if (Rec.Comp.IsValid() && Rec.Tier == TEXT("core"))
			{
				if (AActor* CompOwner = Rec.Comp->GetOwner())
				{
					CompOwner->SetActorHiddenInGame(false);
				}
				Rec.Comp->SetVisibility(true, true);
			}
		}
	}

	const float CollapseMidZ = 0.5f * ((G.GroundZ + 450.f) + (G.TopWorldZ + 500.f));
	const float CollapseHalfZ = 0.5f * ((G.TopWorldZ + 500.f) - (G.GroundZ + 450.f));
	ClearOvergrowthInBox(FVector(SecWx, SecWy, CollapseMidZ), FVector(HalfLenX + 45.f, HalfDepY + 45.f, CollapseHalfZ), G.YawRad);

	// Hide roof bushes / antennas inside this collapsed third so foliage never floats in the air
	if (TArray<FP6BldgCompRec>* CompList = BldgComps.Find(BKey))
	{
		for (FP6BldgCompRec& Rec : *CompList)
		{
			if (!Rec.Comp.IsValid()) continue;
			if (Rec.Tier == TEXT("roof_foliage") || Rec.Tier == TEXT("roof_piece"))
			{
				const float DxR = Rec.Origin.X - G.CenterXY.X;
				const float DyR = Rec.Origin.Y - G.CenterXY.Y;
				const float LxR = DxR * Cs + DyR * Sn;
				if (LxR >= (Lx0 - 80.f) && LxR <= (Lx1 + 80.f))
				{
					Rec.Comp->SetVisibility(false, true);
					Rec.Comp->SetCollisionEnabled(ECollisionEnabled::NoCollision);
					if (AActor* Own = Rec.Comp->GetOwner())
					{
						Own->SetActorHiddenInGame(true);
					}
				}
			}
		}
	}

	// Place / update jagged concrete seam scars on borders with neighboring intact sections
	auto UpdateBorderScar = [&](int32 NeighSecIdx, const FString& BoundName, float BoundLx)
	{
		const FString BoundKey = FString::Printf(TEXT("%s:%s"), *BKey, *BoundName);
		const FString NeighKey = FString::Printf(TEXT("%s:%d"), *BKey, NeighSecIdx);
		if (CollapsedWideSections.Contains(NeighKey))
		{
			// Both adjacent sections collapsed -> remove seam scar
			if (TWeakObjectPtr<AStaticMeshActor>* Existing = ActiveSeamScars.Find(BoundKey))
			{
				if (Existing->IsValid()) SetPoolActorVisible(Existing->Get(), false);
				ActiveSeamScars.Remove(BoundKey);
			}
			return;
		}
		if (PoolSeamScars.Num() > 0 && SeamScarMesh)
		{
			AStaticMeshActor* ScarAct = PoolSeamScars[CursorSeamScar % PoolSeamScars.Num()].Get();
			++CursorSeamScar;
			if (ScarAct)
			{
				const float RoofSlabH = FMath::Max(550.f, BDesc ? (BDesc->RoofZWorld - G.GroundZ) : (G.TopWorldZ - G.GroundZ - 240.f));
				const FVector ScarScale(
					1.35f,
					FMath::Max(0.45f, (HalfDepY * 0.92f) / ScarMeshHalfExt.Y),
					FMath::Max(0.30f, (RoofSlabH * 0.50f) / ScarMeshHalfExt.Z));
				const float BX = G.CenterXY.X + BoundLx * Cs - MidLy * Sn;
				const float BY = G.CenterXY.Y + BoundLx * Sn + MidLy * Cs;
				const FRotator ScarRot(0.f, FMath::RadiansToDegrees(G.YawRad), 0.f);
				const FVector ScarLocalAnchor(ScarMeshOrigin.X, ScarMeshOrigin.Y, ScarMeshOrigin.Z - ScarMeshHalfExt.Z);
				const FVector ScaledOff = ScarRot.RotateVector(ScarLocalAnchor * ScarScale);
				ScarAct->SetActorScale3D(ScarScale);
				ScarAct->SetActorLocationAndRotation(FVector(BX, BY, G.GroundZ) - ScaledOff, ScarRot);
				SetPoolActorVisible(ScarAct, true);
				ActiveSeamScars.Add(BoundKey, ScarAct);
			}
		}
	};

	const int32 RawIdx = G.bFlipWestEast ? (2 - SecIdx) : SecIdx;
	if (SecIdx == 0)
	{
		UpdateBorderScar(1, TEXT("B01"), (RawIdx == 0) ? Lx1 : Lx0);
	}
	else if (SecIdx == 1)
	{
		const float BoundWest = G.bFlipWestEast ? Lx1 : Lx0;
		const float BoundEast = G.bFlipWestEast ? Lx0 : Lx1;
		UpdateBorderScar(0, TEXT("B01"), BoundWest);
		UpdateBorderScar(2, TEXT("B12"), BoundEast);
	}
	else
	{
		UpdateBorderScar(1, TEXT("B12"), (RawIdx == 2) ? Lx0 : Lx1);
	}

	// Register pass-through & cover-exclusion OBB for entire collapsed section volume
	FP6KillOBB SecOBB;
	SecOBB.BKey = BKey;
	SecOBB.Center = FVector(SecWx, SecWy, G.GroundZ + 0.5f * (G.TopWorldZ - G.GroundZ) + 120.f);
	SecOBB.HalfExt = FVector(HalfLenX + 40.f, HalfDepY + 40.f, 0.5f * (G.TopWorldZ - G.GroundZ) + 260.f);
	SecOBB.YawRad = G.YawRad;
	SixAptKillOBBs.Add(SecOBB);

	// Kill all garrison units inside this collapsed third (hide passive Stugna-P so none float in air)
	const FString SecRu = GetSectionNameRu(SecIdx);
	const FString AttStr = FString::Printf(TEXT("АРТА Д-30 #%d"), MissionId);
	const FString BadgeRu = FString::Printf(TEXT("СНОС: %s"), *SecRu);
	for (FP6GarrisonUnit& U : Scenario.Units)
	{
		if (!U.bAlive) continue;
		if (!PointInOBB(SecOBB, U.SpawnLoc + FVector(0.f, 0.f, 75.f))) continue;
		if (U.Cls == TEXT("stugna_p"))
		{
			U.bAlive = false;
			if (U.BodyActor.IsValid()) U.BodyActor->SetActorHiddenInGame(true);
			continue;
		}
		const bool bCook = (U.Cls == TEXT("pickup_aa") || U.Cls == TEXT("aa_system"));
		NeutralizeUnit(U, AttStr, TEXT("arty_d30"), bCook ? FString::Printf(TEXT("СНОС %s+БК"), *SecRu) : BadgeRu, true);
	}

	// Allocate 3D concrete rubble pile mesh at ground level (grown smoothly over 1.65 s)
	TWeakObjectPtr<AStaticMeshActor> RuinPtr;
	FVector RuinScale(1.f, 1.f, 1.f);
	if (PoolSectionRuins.Num() > 0 && RuinWingMesh)
	{
		AStaticMeshActor* RA = PoolSectionRuins[CursorSectionRuin % PoolSectionRuins.Num()].Get();
		++CursorSectionRuin;
		if (RA)
		{
			RuinScale = FVector(
				FMath::Max(0.35f, (HalfLenX * 0.94f) / RuinMeshHalfExt.X),
				FMath::Max(0.45f, (HalfDepY * 0.96f) / RuinMeshHalfExt.Y),
				1.15f);
			const FRotator RuinRot(0.f, FMath::RadiansToDegrees(G.YawRad), 0.f);
			const FVector StartScale(RuinScale.X, RuinScale.Y, RuinScale.Z * 0.14f);
			const FVector RuinLocalAnchor(RuinMeshOrigin.X, RuinMeshOrigin.Y, RuinMeshOrigin.Z - RuinMeshHalfExt.Z);
			const FVector RuinGroundAnchor(SecWx, SecWy, G.GroundZ - 15.f);
			const FVector ScaledOff = RuinRot.RotateVector(RuinLocalAnchor * StartScale);
			RA->SetActorScale3D(StartScale);
			RA->SetActorLocationAndRotation(RuinGroundAnchor - ScaledOff, RuinRot);
			SetPoolActorVisible(RA, true);
			RuinPtr = RA;
		}
	}

	FActiveSectionCollapse Col;
	Col.BKey = BKey;
	Col.SecIdx = SecIdx;
	Col.SecCenterXYGround = SecGroundPt;
	Col.YawRad = G.YawRad;
	Col.HalfLenX = HalfLenX;
	Col.HalfDepY = HalfDepY;
	Col.GroundZ = G.GroundZ;
	Col.TopWorldZ = G.TopWorldZ;
	Col.Duration = 1.65f;
	Col.RuinActor = RuinPtr;
	Col.RuinFinalScale = RuinScale;
	ActiveSectionCollapses.Add(Col);

	// Big collapse 3D volumetric SFX + camera shake + banner
	const FVector Listener = PlayerPawn.IsValid() ? (PlayerPawn->GetActorLocation() + FVector(0.f, 0.f, 160.f)) : SecGroundPt;
	const float DistCm = FVector::Dist(SecGroundPt, Listener);
	const float Delay = FMath::Clamp(DistCm / 34300.f, 0.f, 2.2f);
	ScheduleSound3D(TEXT("heavy_collapse"), SecGroundPt, Delay, 1.18f, 0.94f);
	ScheduleSound3D(TEXT("bldg_rubble_cascade"), SecGroundPt, Delay + 0.14f, 1.05f, 0.88f);
	ScheduleSound3D(TEXT("wall_breach_1"), SecGroundPt + FVector(0.f, 0.f, 650.f), Delay + 0.24f, 0.95f, 0.85f);
	if (PlayerPawn.IsValid())
	{
		PlayerPawn->TriggerArtilleryBlastShake(SecGroundPt, 12, true);
	}
	const FString TitleRu = BDesc ? BDesc->TitleRu : BKey;
	SetStatusBanner(FString::Printf(TEXT("★ ОБРУШЕНА СЕКЦИЯ [%s]: %s! ★"), *SecRu, *TitleRu), 4.5f);
}

void APripyatP6CombatManager::TickSectionCollapses(float DeltaTime)
{
	if (ActiveSectionCollapses.Num() == 0) return;

	for (int32 idx = ActiveSectionCollapses.Num() - 1; idx >= 0; --idx)
	{
		FActiveSectionCollapse& C = ActiveSectionCollapses[idx];
		C.Elapsed += DeltaTime;
		const float Alpha = FMath::Clamp(C.Elapsed / FMath::Max(0.25f, C.Duration), 0.f, 1.f);
		const float SmoothA = Alpha * Alpha * (3.f - 2.f * Alpha);

		// Sweep shader cavity top-down from roof down to ragged ground floor (+52 cm)
		const float BaseCutZ = C.GroundZ + 52.f;
		const float RoofCutZ = C.TopWorldZ + 220.f;
		const float CurBottomCutZ = FMath::Lerp(RoofCutZ - 260.f, BaseCutZ, SmoothA);
		const float CurHalfZ = FMath::Max(160.f, 0.5f * (RoofCutZ - CurBottomCutZ));
		const FVector CutCenter(C.SecCenterXYGround.X, C.SecCenterXYGround.Y, 0.5f * (CurBottomCutZ + RoofCutZ));
		const FVector CutHalfExt(C.HalfLenX, C.HalfDepY, CurHalfZ);

		if (TArray<FP6BldgCompRec>* CompList = BldgComps.Find(C.BKey))
		{
			for (FP6BldgCompRec& Rec : *CompList)
			{
				if (!Rec.Comp.IsValid() || Rec.Tier == TEXT("roof_foliage")) continue;
				ApplyDirectAptSlotToComp(Rec.Comp.Get(), 5 + C.SecIdx, CutCenter, C.YawRad, CutHalfExt);
			}
		}

		// Grow concrete rubble mound smoothly up from ground
		if (C.RuinActor.IsValid() && RuinWingMesh)
		{
			const float ZMul = FMath::Lerp(0.14f, 1.0f, SmoothA);
			const FVector CurScale(C.RuinFinalScale.X, C.RuinFinalScale.Y, C.RuinFinalScale.Z * ZMul);
			const FRotator RuinRot(0.f, FMath::RadiansToDegrees(C.YawRad), 0.f);
			const FVector RuinLocalAnchor(RuinMeshOrigin.X, RuinMeshOrigin.Y, RuinMeshOrigin.Z - RuinMeshHalfExt.Z);
			const FVector RuinGroundAnchor(C.SecCenterXYGround.X, C.SecCenterXYGround.Y, C.GroundZ - 15.f);
			const FVector ScaledOff = RuinRot.RotateVector(RuinLocalAnchor * CurScale);
			C.RuinActor->SetActorScale3D(CurScale);
			C.RuinActor->SetActorLocationAndRotation(RuinGroundAnchor - ScaledOff, RuinRot);
		}

		// Dust & debris waves during progressive collapse
		const int32 WantWave = FMath::FloorToInt(Alpha * 4.5f);
		if (WantWave > C.DustWaveEmitted)
		{
			C.DustWaveEmitted = WantWave;
			const FVector BurstPt(C.SecCenterXYGround.X + RandRange(-450.f, 450.f), C.SecCenterXYGround.Y + RandRange(-450.f, 450.f), CurBottomCutZ + 120.f);
			SpawnSmokePuff(BurstPt, FVector(RandRange(-160.f, 160.f), RandRange(-160.f, 160.f), 190.f), 7.5f, 22.0f, 5.2f, true);
			SpawnSmokePuff(FVector(C.SecCenterXYGround.X, C.SecCenterXYGround.Y, C.GroundZ + 220.f), FVector(RandRange(-220.f, 220.f), RandRange(-220.f, 220.f), 110.f), 8.2f, 25.0f, 6.0f, true);
			SpawnShardBurst(BurstPt, FVector(0.f, 0.f, 1.f), C.GroundZ, 4);
		}

		if (Alpha >= 1.f)
		{
			// If all 3 sections (0, 1, 2) collapsed, hide remaining building meshes and strip their collision
			const bool bAllThreeGone = CollapsedWideSections.Contains(FString::Printf(TEXT("%s:0"), *C.BKey)) &&
									   CollapsedWideSections.Contains(FString::Printf(TEXT("%s:1"), *C.BKey)) &&
									   CollapsedWideSections.Contains(FString::Printf(TEXT("%s:2"), *C.BKey));
			if (bAllThreeGone)
			{
				if (TArray<FP6BldgCompRec>* CompList = BldgComps.Find(C.BKey))
				{
					for (FP6BldgCompRec& Rec : *CompList)
					{
						if (!Rec.Comp.IsValid()) continue;
						Rec.Comp->SetVisibility(false, true);
						Rec.Comp->SetCollisionEnabled(ECollisionEnabled::NoCollision);
						if (AActor* Own = Rec.Comp->GetOwner())
						{
							Own->SetActorHiddenInGame(true);
						}
					}
				}
			}
			ActiveSectionCollapses.RemoveAt(idx);
		}
	}
}

bool APripyatP6CombatManager::MakeSixApartmentBreach(const FVector& ImpLoc, const FVector& ImpNorm, const FString& HitBKeyHint, FP6KillOBB& OutKillOBB)
{
	FString BestBK = HitBKeyHint;
	if (BestBK.IsEmpty())
	{
		BestBK = FindBuildingKeyForHit(nullptr, ImpLoc);
	}
	const FP6BuildingDesc* BDesc = Scenario.Buildings.Find(BestBK);
	if (!BDesc || !BDesc->bIsResidential) return false;

	const float YawRad = FMath::DegreesToRadians(BDesc->YawDeg);
	const float Cs = FMath::Cos(YawRad);
	const float Sn = FMath::Sin(YawRad);
	auto W2L = [&](float Wx, float Wy) -> FVector2D
	{
		const float Dx = Wx - BDesc->CenterWorld.X;
		const float Dy = Wy - BDesc->CenterWorld.Y;
		return FVector2D(Dx * Cs + Dy * Sn, -Dx * Sn + Dy * Cs);
	};
	auto L2W = [&](float Lx, float Ly) -> FVector2D
	{
		return FVector2D(BDesc->CenterWorld.X + Lx * Cs - Ly * Sn, BDesc->CenterWorld.Y + Lx * Sn + Ly * Cs);
	};

	const FVector2D ImpL = W2L(ImpLoc.X, ImpLoc.Y);
	const float ImpLz = ImpLoc.Z - BDesc->CenterWorld.Z;
	const float SxB = BDesc->ScaleXYZ.X, SyB = BDesc->ScaleXYZ.Y, SzB = BDesc->ScaleXYZ.Z;
	const bool bIsTower = (BDesc->NumWings <= 1) || BDesc->Archetype.StartsWith(TEXT("T16"));

	struct FBox2L { float Cx, Cy, Hx, Hy; };
	TArray<FBox2L> FacBoxes, CoreBoxes;
	float ZLo = 0.f, ZHi = 900.f;
	int32 Fl0 = 0, NFloors = 9;
	bool bIsRoof = false;
	FString CellKey;

	if (bIsTower)
	{
		const float FH = 310.f * SzB;
		NFloors = 16;
		const float TopH = NFloors * FH;
		bIsRoof = (FMath::Abs(ImpNorm.Z) >= 0.55f) && (ImpLz >= TopH - 240.f);
		if (bIsRoof)
		{
			Fl0 = NFloors - 3;
			ZLo = Fl0 * FH + 14.f;
			ZHi = NFloors * FH + 140.f;
		}
		else
		{
			const int32 FlHit = FMath::FloorToInt(FMath::Max(0.f, ImpLz) / FH);
			Fl0 = FMath::Clamp(FlHit - 1, 0, NFloors - 3);
			ZLo = Fl0 * FH + 14.f;
			ZHi = (Fl0 + 3) * FH + ((Fl0 >= NFloors - 3 && ImpLz >= TopH - 320.f) ? 140.f : -14.f);
		}
		const float Side = (FMath::Abs(ImpL.X) >= FMath::Abs(ImpL.Y)) ? (ImpL.X < 0.f ? -1.f : 1.f) : (ImpL.Y < 0.f ? -1.f : 1.f);
		if (FMath::Abs(ImpL.X) >= FMath::Abs(ImpL.Y))
		{
			const float Tc = (ImpL.Y < 0.f ? -445.f : 445.f) * SyB;
			const float Ht = 885.f * SyB;
			const float FX0 = Side * 435.f * SxB, FX1 = Side * 1580.f * SxB;
			const float CX0 = Side * 505.f * SxB, CX1 = Side * 1580.f * SxB;
			FacBoxes.Add({0.5f * (FX0 + FX1), Tc, 0.5f * FMath::Abs(FX1 - FX0), Ht});
			CoreBoxes.Add({0.5f * (CX0 + CX1), Tc, 0.5f * FMath::Abs(CX1 - CX0), Ht});
			const FVector2D KW = L2W(0.5f * (Side * 380.f * SxB + FX1), Tc);
			OutKillOBB.Center = FVector(KW.X, KW.Y, BDesc->CenterWorld.Z + 0.5f * (ZLo + ZHi));
			OutKillOBB.HalfExt = FVector(0.5f * FMath::Abs(FX1 - Side * 380.f * SxB) + 70.f, Ht + 70.f, 0.5f * (ZHi - ZLo) + 220.f);
		}
		else
		{
			const float Tc = (ImpL.X < 0.f ? -445.f : 445.f) * SxB;
			const float Ht = 885.f * SxB;
			const float FY0 = Side * 435.f * SyB, FY1 = Side * 1580.f * SyB;
			const float CY0 = Side * 505.f * SyB, CY1 = Side * 1580.f * SyB;
			FacBoxes.Add({Tc, 0.5f * (FY0 + FY1), Ht, 0.5f * FMath::Abs(FY1 - FY0)});
			CoreBoxes.Add({Tc, 0.5f * (CY0 + CY1), Ht, 0.5f * FMath::Abs(CY1 - CY0)});
			const FVector2D KW = L2W(Tc, 0.5f * (Side * 380.f * SyB + FY1));
			OutKillOBB.Center = FVector(KW.X, KW.Y, BDesc->CenterWorld.Z + 0.5f * (ZLo + ZHi));
			OutKillOBB.HalfExt = FVector(Ht + 70.f, 0.5f * FMath::Abs(FY1 - Side * 380.f * SyB) + 70.f, 0.5f * (ZHi - ZLo) + 220.f);
		}
		CellKey = FString::Printf(TEXT("%s_T_%d_%d_%d"), *BestBK, ImpL.X >= 0.f ? 1 : -1, ImpL.Y >= 0.f ? 1 : -1, Fl0);
	}
	else
	{
		const float FH = 320.f * SzB;
		NFloors = BDesc->Archetype.StartsWith(TEXT("K5")) ? 5 : 9;
		const float TopH = NFloors * FH;
		bIsRoof = (FMath::Abs(ImpNorm.Z) >= 0.55f) && (ImpLz >= TopH - 240.f);
		if (bIsRoof)
		{
			Fl0 = NFloors - 3;
			ZLo = Fl0 * FH + 14.f;
			ZHi = NFloors * FH + 140.f;
		}
		else
		{
			const int32 FlHit = FMath::FloorToInt(FMath::Max(0.f, ImpLz) / FH);
			Fl0 = FMath::Clamp(FlHit - 1, 0, NFloors - 3);
			ZLo = Fl0 * FH + 14.f;
			ZHi = (Fl0 + 3) * FH + ((Fl0 >= NFloors - 3 && ImpLz >= TopH - 320.f) ? 140.f : -14.f);
		}

		float HalfLenM = 30.f;
		if (BDesc->Archetype == TEXT("P9_88")) HalfLenM = 44.f;
		else if (BDesc->Archetype == TEXT("K5_56")) HalfLenM = 28.f;
		else if (BDesc->Archetype == TEXT("K5_44")) HalfLenM = 22.f;

		const int32 NBaysWing = FMath::Max(4, FMath::RoundToInt(HalfLenM / 5.4f));
		const int32 TotBays = 2 * NBaysWing;
		const float HalfLenX = HalfLenM * 100.f * SxB;
		const float BayW = (2.f * HalfLenX) / static_cast<float>(TotBays);
		const int32 B0 = FMath::Clamp(FMath::RoundToInt((ImpL.X + HalfLenX) / BayW - 1.5f), 0, TotBays - 3);
		const float XLo = -HalfLenX + B0 * BayW + (B0 == 0 ? 40.f * SxB : 6.f);
		const float XHi = -HalfLenX + (B0 + 3) * BayW - ((B0 + 3 == TotBays) ? 40.f * SxB : 6.f);
		const float CxLoc = 0.5f * (XLo + XHi);
		const float Hx = 0.5f * (XHi - XLo);
		const float Side = (ImpL.Y < -20.f) ? -1.f : ((ImpL.Y > 20.f) ? 1.f : -1.f);

		const float FyL = Side * 0.5f * (104.f + 985.f) * SyB;
		const float Fhy = 0.5f * (985.f - 104.f) * SyB;
		const float CyL = Side * 0.5f * (186.f + 985.f) * SyB;
		const float Chy = 0.5f * (985.f - 186.f) * SyB;
		FacBoxes.Add({CxLoc, FyL, Hx, Fhy});
		CoreBoxes.Add({CxLoc, CyL, Hx, Chy});

		const float KyL = Side * 0.5f * (90.f + 1020.f) * SyB;
		const float Khy = 0.5f * (1020.f - 90.f) * SyB;
		const FVector2D KW = L2W(CxLoc, KyL);
		OutKillOBB.Center = FVector(KW.X, KW.Y, BDesc->CenterWorld.Z + 0.5f * (ZLo + ZHi));
		OutKillOBB.HalfExt = FVector(Hx + 70.f, Khy, 0.5f * (ZHi - ZLo) + 220.f);
		CellKey = FString::Printf(TEXT("%s_W_%d_%d_%d"), *BestBK, Side > 0.f ? 1 : -1, Fl0, B0);
	}

	OutKillOBB.BKey = BestBK;
	OutKillOBB.YawRad = YawRad;

	if (BreachedSixAptKeys.Contains(CellKey))
	{
		return true;
	}
	BreachedSixAptKeys.Add(CellKey);

	if (BDesc->NumWings <= 1)
	{
		UncullWingInteriors(BestBK, 1, BDesc->CenterWorld.Z + ZLo, BDesc->CenterWorld.Z + ZHi);
	}
	else
	{
		UncullWingInteriors(BestBK, 1, BDesc->CenterWorld.Z + ZLo, BDesc->CenterWorld.Z + ZHi);
		UncullWingInteriors(BestBK, 2, BDesc->CenterWorld.Z + ZLo, BDesc->CenterWorld.Z + ZHi);
	}

	const float CzW = BDesc->CenterWorld.Z + 0.5f * (ZLo + ZHi);
	const float HzBox = 0.5f * (ZHi - ZLo);
	int32 Applied = 0;

	if (TArray<FP6BldgCompRec>* CompList = BldgComps.Find(BestBK))
	{
		for (FP6BldgCompRec& Rec : *CompList)
		{
			if (!Rec.Comp.IsValid() || Rec.Tier == TEXT("roof_foliage")) continue;
			const TArray<FBox2L>& Boxes = (Rec.Tier == TEXT("facade")) ? FacBoxes : CoreBoxes;
			for (const FBox2L& B : Boxes)
			{
				const FVector2D WXY = L2W(B.Cx, B.Cy);
				const float ExtWx = FMath::Abs(Cs) * B.Hx + FMath::Abs(Sn) * B.Hy + 140.f;
				const float ExtWy = FMath::Abs(Sn) * B.Hx + FMath::Abs(Cs) * B.Hy + 140.f;
				if (FMath::Abs(Rec.Origin.X - WXY.X) > (Rec.Extent.X + ExtWx) ||
					FMath::Abs(Rec.Origin.Y - WXY.Y) > (Rec.Extent.Y + ExtWy) ||
					FMath::Abs(Rec.Origin.Z - CzW) > (Rec.Extent.Z + HzBox + 35.f))
				{
					continue;
				}
				if (ApplyAptBoxToComp(Rec.Comp.Get(), FVector(WXY.X, WXY.Y, CzW), YawRad, FVector(B.Hx, B.Hy, HzBox)))
				{
					++Applied;
				}
			}
		}
	}

	if (Applied > 0)
	{
		++SixAptBreachCount;
		SixAptKillOBBs.Add(OutKillOBB);
		if (bIsRoof || (OutKillOBB.Center.Z + OutKillOBB.HalfExt.Z) >= (BDesc->RoofZWorld - 120.f))
		{
			ClearOvergrowthInBox(
				FVector(OutKillOBB.Center.X, OutKillOBB.Center.Y, BDesc->RoofZWorld + 80.f),
				FVector(OutKillOBB.HalfExt.X + 40.f, OutKillOBB.HalfExt.Y + 40.f, 340.f),
				OutKillOBB.YawRad);
		}
		return true;
	}
	return false;
}


bool APripyatP6CombatManager::MakeBuildingCrater(const FVector& ImpLoc, const FVector& ImpNorm, float DiamCm)
{
	FVector N = ImpNorm.GetSafeNormal();
	if (N.IsNearlyZero()) N = FVector(0.f, 0.f, 1.f);
	const float EffDiam = FMath::Clamp(DiamCm, 280.f, 760.f);
	const float CutRad = EffDiam * 0.42f;
	const float Pad = CutRad + 85.f;
	const FVector4 CavityVec(ImpLoc.X, ImpLoc.Y, ImpLoc.Z, -CutRad);

	for (const auto& Kv : BldgComps)
	{
		for (const FP6BldgCompRec& Rec : Kv.Value)
		{
			if (!Rec.Comp.IsValid() || Rec.Tier == TEXT("roof_foliage")) continue;
			if (FMath::Abs(Rec.Origin.X - ImpLoc.X) <= (Rec.Extent.X + Pad) &&
				FMath::Abs(Rec.Origin.Y - ImpLoc.Y) <= (Rec.Extent.Y + Pad) &&
				FMath::Abs(Rec.Origin.Z - ImpLoc.Z) <= (Rec.Extent.Z + Pad))
			{
				ApplyHoleToComp(Rec.Comp.Get(), CavityVec);
			}
		}
	}

	if (PoolBldgCraters.Num() > 0)
	{
		if (AStaticMeshActor* A = PoolBldgCraters[CursorBldgCrater % PoolBldgCraters.Num()].Get())
		{
			++CursorBldgCrater;
			const float Sc = FMath::Max(0.45f, EffDiam / 730.f);
			const float DepthSc = (FMath::Abs(N.Z) >= 0.55f) ? 0.68f : 1.0f;
			const FQuat AlignQ = FRotationMatrix::MakeFromZ(N).ToQuat() * FQuat(FVector::UpVector, FMath::DegreesToRadians(RandRange(0.f, 360.f)));
			A->SetActorScale3D(FVector(Sc, Sc, Sc * DepthSc));
			A->SetActorLocationAndRotation(ImpLoc, AlignQ.Rotator());
			SetPoolActorVisible(A, true);
		}
	}
	SpawnScorchDecal(ImpLoc, N, EffDiam * 0.54f);
	return true;
}

bool APripyatP6CombatManager::DamageGarrisonRay(const FVector& Start, const FVector& End, float Damage, const FString& WeaponTag, const FString& AttackerRu, FVector& OutHitLoc, bool& bOutKilled, bool& bOutHitUnit)
{
	bOutKilled = false;
	bOutHitUnit = false;
	const FVector Dir = (End - Start).GetSafeNormal();
	const float MaxLen = FVector::Dist(Start, End);
	if (MaxLen < 1.f) return false;

	int32 BestIdx = INDEX_NONE;
	float BestT = MaxLen;
	for (int32 i = 0; i < Scenario.Units.Num(); ++i)
	{
		const FP6GarrisonUnit& U = Scenario.Units[i];
		if (!U.bAlive) continue;
		const FVector Center = U.SpawnLoc + FVector(0.f, 0.f, U.Cls == TEXT("soldier") ? 95.f : 110.f);
		const float HitR = (U.Cls == TEXT("soldier")) ? 48.f : ((U.Cls == TEXT("pickup_aa")) ? 190.f : 110.f);
		const FVector ToC = Center - Start;
		const float Proj = FVector::DotProduct(ToC, Dir);
		if (Proj < 0.f || Proj > BestT) continue;
		const float PerpSq = ToC.SizeSquared() - Proj * Proj;
		if (PerpSq <= HitR * HitR)
		{
			BestT = Proj;
			BestIdx = i;
		}
	}
	if (BestIdx == INDEX_NONE) return false;

	bOutHitUnit = true;
	OutHitLoc = Start + Dir * BestT;
	FP6GarrisonUnit& Target = Scenario.Units[BestIdx];
	Target.HP -= Damage;
	if (Target.HP <= 0.f)
	{
		bOutKilled = true;
		NeutralizeUnit(Target, AttackerRu, WeaponTag, TEXT(""), true);
	}
	else if (Target.Cls == TEXT("soldier"))
	{
		const bool bHeadHit = (OutHitLoc.Z > Target.SpawnLoc.Z + 142.f);
		InfantrySys.NotifyUnitDamaged(Target.Id, bHeadHit);
	}
	if (AttackerRu.Contains(TEXT("ВЫ")))
	{
		MothershipSys.NotifyPlayerAcousticCue(GetPlayerWorldLoc());
	}
	return true;
}

void APripyatP6CombatManager::DetonateGP25(const FVector& ImpactLoc, const FVector& ImpactNorm, UPrimitiveComponent* HitComp, AActor* HitActor, const FVector& RayDir)
{
	const float FloorZ = FastGroundZ(ImpactLoc.X, ImpactLoc.Y);
	SpawnArtilleryHEExplosion(ImpactLoc, ImpactNorm, FloorZ, HitComp != nullptr, 2);
	SpawnScorchDecal(ImpactLoc, ImpactNorm, 215.f);

	// Localized wall arch breach (`Hole0..7`) on building wall
	bool bBreached = false;
	if (UStaticMeshComponent* SMC = Cast<UStaticMeshComponent>(HitComp))
	{
		if (FMath::Abs(ImpactNorm.Z) < 0.55f)
		{
			const float HW = 70.f;
			const float BZ = FMath::Max(ImpactLoc.Z - 115.f, FloorZ + 3.f);
			const FVector4 HoleVec(ImpactLoc.X, ImpactLoc.Y, BZ, HW);
			if (ApplyHoleToComp(SMC, HoleVec))
			{
				bBreached = true;
				BreachedHoles.Add(HoleVec);
				if (PoolArchRims.Num() > 0)
				{
					if (AStaticMeshActor* Rim = PoolArchRims[CursorArchRim % PoolArchRims.Num()].Get())
					{
						++CursorArchRim;
						const float YawD = FMath::RadiansToDegrees(FMath::Atan2(ImpactNorm.Y, ImpactNorm.X));
						Rim->SetActorLocationAndRotation(FVector(ImpactLoc.X - ImpactNorm.X * 8.f, ImpactLoc.Y - ImpactNorm.Y * 8.f, BZ), FRotator(0.f, YawD, 0.f));
						SetPoolActorVisible(Rim, true);
					}
				}
				const FString BK = FindBuildingKeyForHit(HitActor, ImpactLoc);
				if (!BK.IsEmpty())
				{
					UncullWingInteriors(BK, 1, BZ - 120.f, BZ + 300.f);
					UncullWingInteriors(BK, 2, BZ - 120.f, BZ + 300.f);
				}
			}
		}
	}

	const FVector PlayerLoc = PlayerPawn.IsValid() ? PlayerPawn->GetActorLocation() : ImpactLoc;
	const float DistM = FVector::Dist(ImpactLoc, PlayerLoc) * 0.01f;
	const float Delay = FMath::Clamp(DistM / 343.f, 0.f, 1.5f);
	ScheduleSound3D(bBreached ? ((TotalArtyImpacts % 2 == 0) ? TEXT("wall_breach_1") : TEXT("wall_breach_2")) : TEXT("gp25_boom"), ImpactLoc, Delay, 1.05f);
	ScheduleSound3D(TEXT("arty_canyon_echo"), ImpactLoc + FVector(2800.f, 2100.f, 700.f), Delay + 0.20f, 0.65f);
	if (PlayerPawn.IsValid())
	{
		PlayerPawn->TriggerArtilleryBlastShake(ImpactLoc, 2, bBreached);
	}
	MothershipSys.NotifyPlayerAcousticCue(GetPlayerWorldLoc());
	NotifyExplosionHotZone(ImpactLoc, Config.HotZoneRadiusM * 100.f, Config.HotZoneDurationS);

	const float Rad = Config.Gp25RadiusCm;
	for (FP6GarrisonUnit& U : Scenario.Units)
	{
		if (!U.bAlive) continue;
		const float D = FVector::Dist(U.SpawnLoc, ImpactLoc);
		if (D <= Rad)
		{
			const float Dmg = Config.Gp25Damage * FMath::Max(0.35f, 1.f - D / Rad);
			U.HP -= Dmg;
			if (U.HP <= 0.f)
			{
				NeutralizeUnit(U, TEXT("БОЕЦ [ГП-25]"), TEXT("gp25"), bBreached ? TEXT("ПРОЛОМ") : TEXT(""), true);
			}
			else if (U.Cls == TEXT("soldier"))
			{
				InfantrySys.NotifyUnitDamaged(U.Id, false);
			}
		}
	}
}

bool APripyatP6CombatManager::TryUseNearbyCrate(const FVector& PlayerLoc, bool& bOutNearCrate, float& OutNearestDistCm)
{
	bOutNearCrate = false;
	OutNearestDistCm = 1e9f;
	for (FP6SupplyCrate& C : Scenario.Crates)
	{
		const float D = FVector::Dist(C.Loc, PlayerLoc);
		OutNearestDistCm = FMath::Min(OutNearestDistCm, D);
		if (D <= 280.f && C.Cooldown <= 0.f)
		{
			bOutNearCrate = true;
			C.Cooldown = 18.0f;
			return true;
		}
	}
	return false;
}


void APripyatP6CombatManager::NeutralizeUnit(FP6GarrisonUnit& Unit, const FString& AttackerRu, const FString& WeaponTag, const FString& BadgeRu, bool bTriggerChain)
{
	if (!Unit.bAlive) return;
	Unit.bAlive = false;
	Unit.HP = 0.f;
	++TotalKillsRecorded;
	if (Unit.BodyActor.IsValid())
	{
		Unit.BodyActor->SetActorHiddenInGame(true);
	}
	if (Unit.TurretActor.IsValid())
	{
		Unit.TurretActor->SetActorHiddenInGame(true);
	}
	const bool bHVT = (Unit.Cls != TEXT("soldier"));
	InfantrySys.NotifyUnitKilled(Unit.Id);
	PushKillFeedEvent(AttackerRu, WeaponTag, BadgeRu, Unit.LabelRu, true, bHVT, bTriggerChain);
}

void APripyatP6CombatManager::PushKillFeedEvent(const FString& AttackerRu, const FString& WeaponTag, const FString& BadgeRu, const FString& VictimRu, bool bFriendly, bool bIsHVT, bool bTriggerChain)
{
	++KillFeedSeq;
	FP6KillFeedItem Item;
	Item.Id = KillFeedSeq;
	Item.AttackerRu = AttackerRu;
	Item.WeaponTag = WeaponTag;
	Item.BadgeRu = BadgeRu;
	Item.VictimRu = VictimRu;
	Item.bFriendly = bFriendly;
	Item.bIsHVT = bIsHVT;
	Item.TimeLeft = 8.0f;
	KillFeed.Insert(Item, 0);
	if (KillFeed.Num() > 6) KillFeed.SetNum(6);
	FullMatchKillFeedLog.Add(Item);
	if (FullMatchKillFeedLog.Num() > 400) FullMatchKillFeedLog.RemoveAt(0);

	if (bTriggerChain)
	{
		if ((SimTime - RecentKillChainTime) <= 5.5f)
		{
			RecentKillChainCount++;
		}
		else
		{
			RecentKillChainCount = 1;
		}
		RecentKillChainTime = SimTime;
		if (RecentKillChainCount >= 4)
		{
			StreakBannerRu = FString::Printf(TEXT("★ ULTRA KILL • УЛЬТРА-НАКРЫТИЕ (×%d)! ★"), RecentKillChainCount);
			StreakBannerTimeLeft = 3.2f;
		}
		else if (RecentKillChainCount == 3)
		{
			StreakBannerRu = TEXT("TRIPLE KILL • ТРОЙНОЙ УДАР!");
			StreakBannerTimeLeft = 2.6f;
		}
		else if (RecentKillChainCount == 2)
		{
			StreakBannerRu = TEXT("DOUBLE KILL • ДВОЙНОЕ ПОРАЖЕНИЕ!");
			StreakBannerTimeLeft = 2.2f;
		}
	}
}

void APripyatP6CombatManager::GetHUDCounts(int32& OutSolAlive, int32& OutSolTotal, int32& OutAAAlive, int32& OutAATotal, int32& OutStugnaAlive, float& OutDestroyedPct) const
{
	OutSolAlive = OutSolTotal = OutAAAlive = OutAATotal = OutStugnaAlive = 0;
	for (const FP6GarrisonUnit& U : Scenario.Units)
	{
		if (U.Cls == TEXT("soldier"))
		{
			++OutSolTotal;
			if (U.bAlive) ++OutSolAlive;
		}
		else if (U.Cls == TEXT("stugna_p"))
		{
			if (U.bAlive) ++OutStugnaAlive;
		}
		else
		{
			++OutAATotal;
			if (U.bAlive) ++OutAAAlive;
		}
	}
	const int32 ActiveTot = FMath::Max(1, OutSolTotal + OutAATotal);
	const int32 AliveNow = OutSolAlive + OutAAAlive;
	OutDestroyedPct = 100.f * static_cast<float>(ActiveTot - AliveNow) / static_cast<float>(ActiveTot);
}

void APripyatP6CombatManager::Tick(float DeltaTime)
{
	Super::Tick(DeltaTime);

	if (GfPripyatDeferredExitTimer >= 0.f)
	{
		GfPripyatDeferredExitTimer -= FMath::Clamp(DeltaTime, 0.001f, 0.1f);
		if (GfPripyatDeferredExitTimer <= 0.f)
		{
			GfPripyatDeferredExitTimer = -1.f;
			FGenericPlatformMisc::RequestExit(false);
		}
		return;
	}

	const float RawDt = FMath::Max(0.0005f, DeltaTime);
	const float Dt = FMath::Clamp(RawDt, 0.001f, 0.05f);
	SimTime += Dt;
	if (!bCaptureCombatPaused)
	{
		if (MatchTimerLeftS > 0.f) MatchTimerLeftS = FMath::Max(0.f, MatchTimerLeftS - Dt);
	}
	if (DatasetCaptureHideFrames > 0 && PendingDatasetShotPath.IsEmpty())
	{
		--DatasetCaptureHideFrames;
		if (DatasetCaptureHideFrames <= 0 && PlayerPawn.IsValid())
		{
			PlayerPawn->SetSuppressWeaponView(false);
		}
	}
	NearBuildingUncullAcc += Dt;
	if (NearBuildingUncullAcc >= 0.35f && PlayerPawn.IsValid())
	{
		NearBuildingUncullAcc = 0.f;
		const FString NearBK = FindNearestBuildingKey(PlayerPawn->GetActorLocation(), 2800.f);
		if (!NearBK.IsEmpty())
		{
			UncullAllComponentsForBuilding(NearBK);
		}
	}
	if (ArtyCooldownLeftS > 0.f) ArtyCooldownLeftS = FMath::Max(0.f, ArtyCooldownLeftS - Dt);
	if (StatusBannerTimeLeft > 0.f) StatusBannerTimeLeft = FMath::Max(0.f, StatusBannerTimeLeft - Dt);
	if (StreakBannerTimeLeft > 0.f) StreakBannerTimeLeft = FMath::Max(0.f, StreakBannerTimeLeft - Dt);

	if (FlashTimer > 0.f)
	{
		FlashTimer = FMath::Max(0.f, FlashTimer - Dt);
		if (FlashTimer <= 0.f && FlashLightActor.IsValid())
		{
			if (UPointLightComponent* PLC = FlashLightActor->PointLightComponent) PLC->SetIntensity(0.f);
			FlashLightActor->SetActorHiddenInGame(true);
		}
	}

	for (FP6SupplyCrate& C : Scenario.Crates)
	{
		if (C.Cooldown > 0.f) C.Cooldown = FMath::Max(0.f, C.Cooldown - Dt);
	}
	for (int32 i = KillFeed.Num() - 1; i >= 0; --i)
	{
		KillFeed[i].TimeLeft -= Dt;
		if (KillFeed[i].TimeLeft <= 0.f) KillFeed.RemoveAt(i);
	}
	for (int32 i = SalvoCards.Num() - 1; i >= 0; --i)
	{
		SalvoCards[i].TimeLeft -= Dt;
		if (SalvoCards[i].TimeLeft <= 0.f) SalvoCards.RemoveAt(i);
	}

	// FPS / FrameTime Rolling Tracker
	const float CurFrameMs = RawDt * 1000.f;
	const float SmoothedFPS = 1000.f / FMath::Max(1.0f, CurFrameMs);
	LiveFrameMs = LiveFrameMs * 0.88f + CurFrameMs * 0.12f;
	LiveFPS = 1000.f / FMath::Max(1.0f, LiveFrameMs);
	const uint32 GtCycles = FPlatformTime::Cycles() - GStartTime;
	(void)GtCycles;
	LiveGameMs = FPlatformTime::ToMilliseconds(GGameThreadTime);

	FpsAccTime += RawDt;
	FpsAccFrames++;
	if (FpsAccTime >= 0.25)
	{
		AvgFPS = AvgFPS * 0.7f + (static_cast<float>(FpsAccFrames) / static_cast<float>(FpsAccTime)) * 0.3f;
		FpsAccTime = 0.0;
		FpsAccFrames = 0;
	}

	PerfSampleAcc += Dt;
	if (PerfSampleAcc >= 1.0f)
	{
		PerfSampleAcc -= 1.0f;
		int32 SA, ST, AA, AT, Stg;
		float Dpct;
		GetHUDCounts(SA, ST, AA, AT, Stg, Dpct);
		FPerSecSample Smp;
		Smp.Sec = NextPerfSec++;
		Smp.FPS = LiveFPS;
		Smp.FrameMs = LiveFrameMs;
		Smp.GameMs = LiveGameMs;
		Smp.Crimson = CrimsonAlpha;
		Smp.Fog = BarrageFogAlpha;
		Smp.Alive = SA + AA;
		PerfHistory.Add(Smp);
	}

	if (bAutoBarrage && SimTime >= NextAutoBarrageT && ArtyCooldownLeftS <= 0.f && !bAutoVerifyMode && !bCaptureCombatPaused)
	{
		NextAutoBarrageT = SimTime + Config.AutoBarrageIntervalS;
		// Pick live cluster or building center in P6
		FVector TargetAim = Scenario.Buildings.Contains(TEXT("res_78")) ? Scenario.Buildings[TEXT("res_78")].CenterWorld : (Scenario.CityOffset + FVector(-9500.f, 23500.f, 200.f));
		for (const FP6GarrisonUnit& U : Scenario.Units)
		{
			if (U.bAlive && U.Cls != TEXT("stugna_p"))
			{
				TargetAim = U.SpawnLoc;
				break;
			}
		}
		RequestFireMission(TargetAim, true);
	}

	const EP6CameraMode CurCam = PlayerPawn.IsValid() ? PlayerPawn->GetCameraMode() : EP6CameraMode::SoldierAK47;
	if (!bCaptureCombatPaused)
	{
		TickIncomingShells(Dt);
		TickSectionCollapses(Dt);
		TickSuppressionRecovery();
		InfantrySys.Tick(Dt, SimTime);
		AirDefenseSys.Tick(Dt, SimTime);
		FpvSys.Tick(Dt, CurCam == EP6CameraMode::FpvGoggles43);
		MothershipSys.Tick(Dt, CurCam, CurCam == EP6CameraMode::ReconMothership);
	}
	else
	{
		MothershipSys.TickPausedReconView(Dt, CurCam);
		if (CurCam == EP6CameraMode::FpvGoggles43)
		{
			FpvSys.TickPausedGoggles(Dt);
		}
	}
	TickFlipbooks(Dt);
	TickSmokesAndShards(Dt);
	TickFallingLeaves(Dt);
	TickAtmosphere(Dt);
	TickAudioQueue(Dt);
	UpdateVisualPanoramaMode(false);

	VerifyMaxMovingAgents = FMath::Max(VerifyMaxMovingAgents, InfantrySys.GetMovingAgentCount());
	VerifyCrimsonPeak = FMath::Max(VerifyCrimsonPeak, CrimsonAlpha);
	VerifyFogPeak = FMath::Max(VerifyFogPeak, BarrageFogAlpha);
	VerifyPeakFpvAudioVoices = FMath::Max(VerifyPeakFpvAudioVoices, FpvSys.GetActiveAudioVoiceCount());
	if (MothershipSys.IsDroneAudioPlaying()) bVerifyMothershipAudioOk = true;

	if (!bCapturedFiveMinResult && MatchTimerLeftS <= 0.f)
	{
		bCapturedFiveMinResult = true;
		int32 SA, ST, AA, AT, Stg;
		GetHUDCounts(SA, ST, AA, AT, Stg, FiveMinDestroyedPct);
		FiveMinSoldiersAlive = SA;
		FiveMinAAAlive = AA;
	}

	if (bDatasetCaptureSelfTest)
	{
		TickDatasetCaptureSelfTest(Dt);
	}
	else if (bTestHunterPpo80Mode)
	{
		TickTestHunterPPO80(Dt);
	}
	else if (bTestPlayerHuntMode)
	{
		TickTestPlayerHuntAndSightings(Dt);
	}
	else if (bCaptureMothershipPlayerMode)
	{
		TickCaptureMothershipPlayerView(Dt);
	}
	else if (bFullAutoVerifyMode)
	{
		TickFullAutoVerify(Dt);
	}
	else if (bAutoVerifyMode)
	{
		TickAutoVerify(Dt);
	}

	ReportWriteAcc += Dt;
	if (ReportWriteAcc >= 10.f)
	{
		ReportWriteAcc = 0.f;
		WriteMatchReportJson(false);
	}
}

void APripyatP6CombatManager::TickSuppressionRecovery()
{
	for (FP6GarrisonUnit& U : Scenario.Units)
	{
		if (U.bAlive && U.bDucked && SimTime > U.SuppressedUntil && U.HP >= 45.f)
		{
			U.bDucked = false;
			if (U.BodyActor.IsValid())
			{
				U.SpawnLoc = U.BaseLoc;
				U.BodyActor->SetActorLocationAndRotation(U.SpawnLoc, FRotator(0.f, U.YawDeg, 0.f));
			}
		}
	}
}

void APripyatP6CombatManager::TickIncomingShells(float Dt)
{
	if (ActiveShells.Num() == 0) return;

	UWorld* W = GetWorld();
	FCollisionQueryParams QP(SCENE_QUERY_STAT(P6ShellRay), false);
	QP.AddIgnoredActors(WorldOnlyIgnoreActors);

	int32 DetonatedThisFrame = 0;
	for (int32 i = ActiveShells.Num() - 1; i >= 0; --i)
	{
		FIncomingShell& Sh = ActiveShells[i];
		if (Sh.FireDelay > 0.f)
		{
			Sh.FireDelay -= Dt;
			if (Sh.FireDelay <= 0.f && !Sh.bShotPlayed)
			{
				Sh.bShotPlayed = true;
				PlaySound2DImmediate(TEXT("arty_distant_shot"), 0.55f);
				SetPoolActorVisible(Sh.VisualActor.Get(), true);
			}
			continue;
		}

		if (!Sh.bTraced && W)
		{
			Sh.bTraced = true;
			const float Slope = 0.105f;
			const float ZSpan = 16500.f;
			const float ZBelow = 4200.f;
			const FVector RStart(Sh.NominalAim.X - Sh.GunAlong2D.X * ZSpan * Slope, Sh.NominalAim.Y - Sh.GunAlong2D.Y * ZSpan * Slope, Sh.NominalAim.Z + ZSpan);
			const FVector REnd(Sh.NominalAim.X + Sh.GunAlong2D.X * ZBelow * Slope, Sh.NominalAim.Y + Sh.GunAlong2D.Y * ZBelow * Slope, Sh.NominalAim.Z - ZBelow);
			FHitResult Hit;
			if (W->LineTraceSingleByChannel(Hit, RStart, REnd, ECC_Visibility, QP))
			{
				Sh.ImpactLoc = Hit.ImpactPoint;
				Sh.ImpactNorm = Hit.ImpactNormal;
				Sh.HitActor = Hit.GetActor();
				Sh.HitComp = Hit.GetComponent();
				Sh.HitBKey = FindBuildingKeyForHit(Hit.GetActor(), Hit.ImpactPoint);
				const float FlZ = FastGroundZ(Sh.ImpactLoc.X, Sh.ImpactLoc.Y);
				if (IsPointInBreach(Sh.ImpactLoc))
				{
					Sh.ImpactLoc.Z = FlZ + 115.f;
					Sh.ImpactNorm = FVector(0.f, 0.f, 1.f);
					Sh.bHitBuilding = false;
				}
				else
				{
					Sh.bHitBuilding = !Sh.HitBKey.IsEmpty() || (FMath::Abs(Sh.ImpactNorm.Z) < 0.55f) || (Sh.ImpactLoc.Z > FlZ + 220.f);
				}
			}
			else
			{
				const float FlZ = FastGroundZ(Sh.NominalAim.X, Sh.NominalAim.Y);
				Sh.ImpactLoc = FVector(Sh.NominalAim.X, Sh.NominalAim.Y, FlZ + 6.f);
				Sh.ImpactNorm = FVector(0.f, 0.f, 1.f);
				Sh.bHitBuilding = false;
			}
			Sh.StartLoc = Sh.ImpactLoc - (Sh.ImpactLoc - RStart).GetSafeNormal() * 11500.f;
		}

		if (!Sh.bShotPlayed)
		{
			Sh.bShotPlayed = true;
			PlaySound3DImmediate(TEXT("arty_distant_shot"), Sh.StartLoc, 0.78f);
			SetPoolActorVisible(Sh.VisualActor.Get(), true);
		}

		Sh.Elapsed += Dt;
		const float RemT = Sh.Duration - Sh.Elapsed;
		const float ShellAlphaApprox = FMath::Min(1.f, Sh.Elapsed / FMath::Max(0.1f, Sh.Duration));
		const FVector ShellAudioLoc = FMath::Lerp(Sh.StartLoc, Sh.ImpactLoc, ShellAlphaApprox) + FVector(0.f, 0.f, 1800.f);
		if (!Sh.bFlightPlayed && Sh.Elapsed >= 0.42f && RemT > 1.45f)
		{
			Sh.bFlightPlayed = true;
			if ((SimTime - LastFlightSfxT) >= 0.24f)
			{
				LastFlightSfxT = SimTime;
				PlaySound3DImmediate((Sh.Index % 2 == 0) ? TEXT("arty_shell_flight_1") : TEXT("arty_shell_flight_2"), ShellAudioLoc, 0.72f);
			}
		}
		if (!Sh.bWhistlePlayed && RemT <= 1.38f)
		{
			Sh.bWhistlePlayed = true;
			if ((SimTime - LastWhistleSfxT) >= 0.14f)
			{
				LastWhistleSfxT = SimTime;
				PlaySound3DImmediate((Sh.Index % 2 == 0) ? TEXT("arty_whistle") : TEXT("arty_whistle_2"), ShellAudioLoc, 0.85f);
			}
		}

		const float Alpha = FMath::Min(1.f, Sh.Elapsed / FMath::Max(0.1f, Sh.Duration));
		if (Sh.VisualActor.IsValid() && Alpha < 1.f)
		{
			SetPoolActorVisible(Sh.VisualActor.Get(), true);
			const float Arc = FMath::Sin(Alpha * PI) * 2400.f;
			const FVector CurP = FMath::Lerp(Sh.StartLoc, Sh.ImpactLoc, Alpha) + FVector(0.f, 0.f, Arc);
			const float A2 = FMath::Min(1.f, Alpha + 0.02f);
			const FVector NextP = FMath::Lerp(Sh.StartLoc, Sh.ImpactLoc, A2) + FVector(0.f, 0.f, FMath::Sin(A2 * PI) * 2400.f);
			const FVector Tang = (NextP - CurP).GetSafeNormal();
			Sh.VisualActor->SetActorLocationAndRotation(CurP, FRotationMatrix::MakeFromZ(Tang).Rotator());

			if (Alpha >= 0.38f)
			{
				Sh.TrailAcc += Dt;
				if (Sh.TrailAcc >= 0.14f)
				{
					Sh.TrailAcc = 0.f;
					SpawnSmokePuff(CurP, FVector(35.f, -25.f, 40.f), 1.6f, 4.2f, 1.35f, false);
				}
			}
			if (bFullAutoVerifyMode && Alpha >= 0.12f)
			{
				if (UStaticMeshComponent* VSMC = Sh.VisualActor->GetStaticMeshComponent())
				{
					if (!Sh.VisualActor->IsHidden() && VSMC->IsVisible())
					{
						++VerifyVisibleFallingShells;
					}
				}
			}
		}

		if (Alpha >= 1.f)
		{
			SetPoolActorVisible(Sh.VisualActor.Get(), false);
			if (DetonatedThisFrame < 1)
			{
				++DetonatedThisFrame;
				FIncomingShell Copy = Sh;
				ActiveShells.RemoveAt(i);
				DetonateShell(Copy);
			}
		}
	}
}

void APripyatP6CombatManager::TickFlipbooks(float Dt)
{
	if (ActiveFlipbooks.Num() == 0) return;
	const FVector CamLoc = GetActiveCameraLoc();
	static const FName NameFrame(TEXT("Frame"));
	static const FName NameFlash(TEXT("FlashBoost"));
	static const FName NameAlpha(TEXT("AlphaMul"));

	for (int32 i = ActiveFlipbooks.Num() - 1; i >= 0; --i)
	{
		FActiveFlipbook& It = ActiveFlipbooks[i];
		bool bJustShown = false;
		if (It.Delay > 0.f)
		{
			It.Delay -= Dt;
			if (It.Delay <= 0.f && !It.bShown)
			{
				It.bShown = true;
				bJustShown = true;
				SetPoolActorVisible(It.Actor.Get(), true);
			}
			else
			{
				continue;
			}
		}

		if (!bJustShown) It.Elapsed += Dt;
		const float Prog = FMath::Min(1.f, It.Elapsed / FMath::Max(0.05f, It.Duration));
		if (Prog >= 1.f || !It.Actor.IsValid())
		{
			SetPoolActorVisible(It.Actor.Get(), false);
			ActiveFlipbooks.RemoveAt(i);
			continue;
		}

		const float DampXY = FMath::Max(0.f, 1.f - 1.10f * Dt);
		const float DampZ = FMath::Max(0.f, 1.f - 0.45f * Dt);
		It.Vel.X *= DampXY;
		It.Vel.Y *= DampXY;
		It.Vel.Z *= DampZ;
		It.Loc += It.Vel * Dt;

		const float Sc = It.Scale0 + (It.Scale1 - It.Scale0) * (1.f - FMath::Pow(1.f - Prog, 2.2f));
		const float Fr = FMath::Min(63.f, It.FrameStart + (63.f - It.FrameStart) * FMath::Pow(Prog, It.FramePow));
		const float Flash = It.FlashPeak * FMath::Square(FMath::Max(0.f, 1.f - Prog / 0.22f)) + 0.22f;
		const float Alpha = (Prog < 0.72f) ? It.AlphaPeak : FMath::Max(0.f, It.AlphaPeak * (1.f - (Prog - 0.72f) / 0.28f));

		It.Actor->SetActorLocationAndRotation(It.Loc, FaceCamRot(It.Loc, CamLoc, It.RollDeg));
		if (UStaticMeshComponent* SMC = It.Actor->GetStaticMeshComponent()) SMC->SetWorldScale3D(FVector(1.f, Sc, Sc));
		if (It.MID.IsValid())
		{
			const int32 FrI = FMath::FloorToInt(Fr);
			if (FrI != It.LastFrameInt)
			{
				It.LastFrameInt = FrI;
				It.MID->SetScalarParameterValue(NameFrame, Fr);
			}
			It.MID->SetScalarParameterValue(NameFlash, Flash);
			It.MID->SetScalarParameterValue(NameAlpha, Alpha);
		}
	}
}

void APripyatP6CombatManager::TickSmokesAndShards(float Dt)
{
	const FVector CamLoc = GetActiveCameraLoc();
	for (int32 i = ActiveSmokes.Num() - 1; i >= 0; --i)
	{
		FActiveSmokePuff& S = ActiveSmokes[i];
		S.Elapsed += Dt;
		const float Prog = S.Elapsed / FMath::Max(0.05f, S.Duration);
		if (Prog >= 1.f || !S.Actor.IsValid())
		{
			SetPoolActorVisible(S.Actor.Get(), false);
			ActiveSmokes.RemoveAt(i);
			continue;
		}
		S.Vel.X *= FMath::Max(0.f, 1.f - 0.55f * Dt);
		S.Vel.Y *= FMath::Max(0.f, 1.f - 0.55f * Dt);
		S.Loc += S.Vel * Dt;
		S.Spin += S.VSpin * Dt;
		const float Sc = FMath::Lerp(S.Scale0, S.Scale1, FMath::Min(1.f, Prog * 1.15f));
		S.Actor->SetActorLocationAndRotation(S.Loc, FaceCamRot(S.Loc, CamLoc, S.Spin));
		if (UStaticMeshComponent* SMC = S.Actor->GetStaticMeshComponent())
		{
			SMC->SetWorldScale3D(FVector(1.f, Sc, Sc));
			const TArray<UMaterialInterface*>& Mats = S.bIsDust ? DustStageMats : SmokeStageMats;
			if (Mats.Num() > 0)
			{
				const int32 StIdx = FMath::Clamp(FMath::FloorToInt(Prog * static_cast<float>(Mats.Num())), 0, Mats.Num() - 1);
				if (StIdx != S.LastStage && Mats[StIdx])
				{
					S.LastStage = StIdx;
					SMC->SetMaterial(0, Mats[StIdx]);
				}
			}
		}
	}

	for (int32 i = ActiveShards.Num() - 1; i >= 0; --i)
	{
		FActiveShard& Sh = ActiveShards[i];
		Sh.Age += Dt;
		if (Sh.Age >= 4.0f || !Sh.Actor.IsValid())
		{
			SetPoolActorVisible(Sh.Actor.Get(), false);
			ActiveShards.RemoveAt(i);
			continue;
		}
		Sh.Vel.Z -= 980.f * Dt;
		Sh.Loc += Sh.Vel * Dt;
		Sh.Rot.Pitch += Sh.SpinRate.X * Dt;
		Sh.Rot.Yaw += Sh.SpinRate.Y * Dt;
		Sh.Rot.Roll += Sh.SpinRate.Z * Dt;
		if (Sh.Loc.Z <= Sh.FloorZ)
		{
			Sh.Loc.Z = Sh.FloorZ;
			if (Sh.Bounces < 2 && FMath::Abs(Sh.Vel.Z) > 90.f)
			{
				Sh.Vel.Z = -Sh.Vel.Z * 0.35f;
				Sh.Vel.X *= 0.55f;
				Sh.Vel.Y *= 0.55f;
				Sh.Bounces++;
			}
			else
			{
				Sh.Vel = FVector::ZeroVector;
				Sh.SpinRate = FVector::ZeroVector;
			}
		}
		Sh.Actor->SetActorLocationAndRotation(Sh.Loc, Sh.Rot);
	}
}

void APripyatP6CombatManager::TickAtmosphere(float Dt)
{
	if (BlastWaveMPC && (SimTime - LastBlastWaveT) <= 3.8f)
	{
		if (UWorld* W = GetWorld())
		{
			UKismetMaterialLibrary::SetScalarParameterValue(W, BlastWaveMPC, TEXT("BlastTime"), SimTime);
		}
	}
	const bool bAnyActive = (CrimsonAlpha > 1e-4f) || (BarrageFogAlpha > 1e-4f) || (CrimsonTarget > 1e-4f) || (BarrageFogTarget > 1e-4f);
	if (!bAnyActive)
	{
		if (Config.bDynamicSunCycle)
		{
			AtmoUpdateAcc += Dt;
			if (AtmoUpdateAcc >= 0.066f)
			{
				AtmoUpdateAcc = 0.f;
				ApplyBarrageAtmosphere(true);
			}
		}
		return;
	}

	if (CrimsonAlpha < CrimsonTarget)
	{
		CrimsonAlpha = FMath::Min(CrimsonTarget, CrimsonAlpha + Dt * 0.55f);
	}
	else if (CrimsonHoldLeft > 0.f)
	{
		CrimsonHoldLeft = FMath::Max(0.f, CrimsonHoldLeft - Dt);
	}
	else
	{
		CrimsonTarget = 0.f;
		CrimsonAlpha = FMath::Max(0.f, CrimsonAlpha - Dt / FMath::Max(1.f, Config.CrimsonDecayS));
	}

	if (BarrageFogAlpha < BarrageFogTarget)
	{
		BarrageFogAlpha = FMath::Min(BarrageFogTarget, BarrageFogAlpha + Dt * 0.42f);
	}
	else if (BarrageFogHoldLeft > 0.f)
	{
		BarrageFogHoldLeft = FMath::Max(0.f, BarrageFogHoldLeft - Dt);
	}
	else
	{
		BarrageFogTarget = 0.f;
		BarrageFogAlpha = FMath::Max(0.f, BarrageFogAlpha - Dt / FMath::Max(1.f, Config.FogDecayS));
	}

	AtmoUpdateAcc += Dt;
	const bool bSettled = (CrimsonAlpha <= 1e-4f && BarrageFogAlpha <= 1e-4f && CrimsonTarget <= 1e-4f && BarrageFogTarget <= 1e-4f);
	if (AtmoUpdateAcc >= 0.066f || bSettled)
	{
		AtmoUpdateAcc = 0.f;
		ApplyBarrageAtmosphere(bSettled);
	}
}

void APripyatP6CombatManager::TickAudioQueue(float Dt)
{
	for (int32 i = ScheduledSounds.Num() - 1; i >= 0; --i)
	{
		ScheduledSounds[i].DelayLeft -= Dt;
		if (ScheduledSounds[i].DelayLeft <= 0.f)
		{
			if (ScheduledSounds[i].bIs3D)
			{
				PlaySound3DImmediate(ScheduledSounds[i].Key, ScheduledSounds[i].WorldLoc, ScheduledSounds[i].Volume, ScheduledSounds[i].Pitch);
			}
			else
			{
				PlaySound2DImmediate(ScheduledSounds[i].Key, ScheduledSounds[i].Volume, ScheduledSounds[i].Pitch);
			}
			ScheduledSounds.RemoveAt(i);
		}
	}
}

void APripyatP6CombatManager::TickAutoVerify(float Dt)
{
	AutoVerifyTimer -= Dt;
	if (!PlayerPawn.IsValid()) return;

	auto GrabShot = [&](const FString& FileName)
	{
		PendingShotPath = FString(TEXT("C:/Users/123/.gemini/antigravity/brain/b359da5a-027c-4696-939b-3e31945ac864/")) + FileName;
		FScreenshotRequest::RequestScreenshot(true);
	};

	const FVector AimCourtyard = (Scenario.Buildings.Contains(TEXT("res_78"))
		? (Scenario.Buildings[TEXT("res_78")].CenterWorld + FVector(0.f, 0.f, 650.f))
		: (PlayerPawn->GetActorLocation() + PlayerPawn->GetActorForwardVector() * 4800.f));

	if (AutoVerifyStep == 0 && AutoVerifyTimer <= 0.f)
	{
		// Aim soldier toward Courtyard & House #7, fire short AK-47 burst, call Stage 0 (2 shells)
		const FVector Dir = (AimCourtyard - (PlayerPawn->GetActorLocation() + FVector(0.f, 0.f, 168.f))).GetSafeNormal();
		FRotator AimR = Dir.Rotation();
		AimR.Pitch = 12.f;
		PlayerPawn->ForcePoseAndTarget(PlayerPawn->GetActorLocation(), AimR);
		PlayerPawn->ResetBlastShakePeak();
		RequestFireMission(AimCourtyard, false);
		VerifySalvo1Shells = SalvoCards.Num() > 0 ? SalvoCards[0].TotalShells : 0;
		AutoVerifyStep = 1;
		AutoVerifyTimer = 5.4f;
	}
	else if (AutoVerifyStep == 1 && AutoVerifyTimer <= 0.f)
	{
		VerifyTest1Crimson = CrimsonAlpha;
		VerifyTest1Fog = BarrageFogAlpha;
		GrabShot(TEXT("native_exe_01_2shells_ak47_hud.png"));
		// Trigger Stage 1 (5-10 shells) on same sector
		ArtyCooldownLeftS = 0.f;
		RequestFireMission(AimCourtyard, false);
		VerifySalvo2Shells = SalvoCards.Num() > 0 ? SalvoCards[0].TotalShells : 0;
		AutoVerifyStep = 2;
		AutoVerifyTimer = 6.8f;
	}
	else if (AutoVerifyStep == 2 && AutoVerifyTimer <= 0.f)
	{
		VerifyTest2Crimson = CrimsonAlpha;
		VerifyTest2Fog = BarrageFogAlpha;
		GrabShot(TEXT("native_exe_02_5to10_crimson_sky.png"));
		// Trigger Stage 2 (10-12 shells) on dense cluster
		ArtyCooldownLeftS = 0.f;
		RequestFireMission(AimCourtyard, false);
		VerifySalvo3Shells = SalvoCards.Num() > 0 ? SalvoCards[0].TotalShells : 0;
		VerifyBarrageFpsSamples.Reset();
		AutoVerifyStep = 3;
		AutoVerifyTimer = 9.2f;
	}
	else if (AutoVerifyStep == 3)
	{
		VerifyBarrageFpsSamples.Add(LiveFPS);
		if (AutoVerifyTimer <= 0.f)
		{
			VerifyTest3PeakCrimson = CrimsonAlpha;
			VerifyTest3PeakFog = BarrageFogAlpha;
			GrabShot(TEXT("native_exe_03_10to12_crimson_fog_peak.png"));
			AutoVerifyStep = 4;
			AutoVerifyTimer = 15.0f;
		}
	}
	else if (AutoVerifyStep == 4)
	{
		VerifyBarrageFpsSamples.Add(LiveFPS);
		if (AutoVerifyTimer <= 0.f)
		{
			VerifyTest3DissCrimson = CrimsonAlpha;
			VerifyTest3DissFog = BarrageFogAlpha;
			bVerifyConfigReloadOk = ReloadConfigHot();
			GrabShot(TEXT("native_exe_04_fog_dissipating_high_fps.png"));
			AutoVerifyStep = 5;
			AutoVerifyTimer = 0.8f;
		}
	}
	else if (AutoVerifyStep == 5 && AutoVerifyTimer <= 0.f)
	{
		float SumF = 0.f;
		for (float V : VerifyBarrageFpsSamples) SumF += V;
		const float BarrageMeanFPS = VerifyBarrageFpsSamples.Num() > 0 ? (SumF / static_cast<float>(VerifyBarrageFpsSamples.Num())) : LiveFPS;
		const float ShakePeak = PlayerPawn.IsValid() ? PlayerPawn->GetBlastShakePeakDeg() : 0.f;

		const FString JsonOut = FString::Printf(
			TEXT("{\n  \"salvo1_shells\": %d,\n  \"salvo2_shells\": %d,\n  \"salvo3_shells\": %d,\n  \"shake_peak_deg\": %.3f,\n  \"test1_crimson\": %.3f,\n  \"test1_fog\": %.3f,\n  \"test2_crimson\": %.3f,\n  \"test2_fog\": %.3f,\n  \"test3_peak_crimson\": %.3f,\n  \"test3_peak_fog\": %.3f,\n  \"test3_diss_crimson\": %.3f,\n  \"test3_diss_fog\": %.3f,\n  \"six_apt_breaches\": %d,\n  \"config_reload_ok\": %s,\n  \"avg_fps\": %.2f,\n  \"live_frame_ms\": %.2f\n}\n"),
			VerifySalvo1Shells, VerifySalvo2Shells, VerifySalvo3Shells, ShakePeak,
			VerifyTest1Crimson, VerifyTest1Fog, VerifyTest2Crimson, VerifyTest2Fog,
			VerifyTest3PeakCrimson, VerifyTest3PeakFog, VerifyTest3DissCrimson, VerifyTest3DissFog,
			SixAptBreachCount, bVerifyConfigReloadOk ? TEXT("true") : TEXT("false"),
			BarrageMeanFPS, LiveFrameMs);

		const FString VerifyPath = TEXT("C:/Users/123/.gemini/antigravity/brain/b359da5a-027c-4696-939b-3e31945ac864/scratch/native_stage1_verify.json");
		FFileHelper::SaveStringToFile(JsonOut, *VerifyPath, FFileHelper::EEncodingOptions::ForceUTF8WithoutBOM);
		WriteMatchReportJson(true);
		FGenericPlatformMisc::RequestExit(false);
		AutoVerifyStep = 6;
	}
}

void APripyatP6CombatManager::WriteMatchReportJson(bool bFinal)
{
	if (bFinal)
	{
		GbPripyatAudioShuttingDown = true;
		ScheduledSounds.Reset();
		FpvSys.StopAllDroneAudio();
		MothershipSys.StopDroneAudio();
		if (AmbienceComp && IsValid(AmbienceComp))
		{
			AmbienceComp->Stop();
			AmbienceComp = nullptr;
		}
	}
	int32 SA, ST, AA, AT, Stg;
	float Dpct;
	GetHUDCounts(SA, ST, AA, AT, Stg, Dpct);
	if (!bCapturedFiveMinResult)
	{
		FiveMinSoldiersAlive = SA;
		FiveMinAAAlive = AA;
		FiveMinDestroyedPct = Dpct;
	}
	float MeanFps = LiveFPS;
	if (PerfHistory.Num() > 0)
	{
		double S = 0.0;
		for (const FPerSecSample& P : PerfHistory) S += P.FPS;
		MeanFps = static_cast<float>(S / static_cast<double>(PerfHistory.Num()));
	}

	FString PerSecJson = TEXT("[\n");
	for (int32 i = 0; i < PerfHistory.Num(); ++i)
	{
		const FPerSecSample& P = PerfHistory[i];
		PerSecJson += FString::Printf(TEXT("    {\"sec\": %d, \"fps\": %.1f, \"frame_ms\": %.2f, \"game_ms\": %.2f, \"crimson\": %.2f, \"fog\": %.2f, \"alive\": %d}%s\n"),
			P.Sec, P.FPS, P.FrameMs, P.GameMs, P.Crimson, P.Fog, P.Alive, (i + 1 < PerfHistory.Num()) ? TEXT(",") : TEXT(""));
	}
	PerSecJson += TEXT("  ]");

	FString KfJson = TEXT("[\n");
	for (int32 i = 0; i < FullMatchKillFeedLog.Num(); ++i)
	{
		const FP6KillFeedItem& K = FullMatchKillFeedLog[i];
		KfJson += FString::Printf(TEXT("    {\"id\": %d, \"attacker\": \"%s\", \"weapon\": \"%s\", \"badge\": \"%s\", \"victim\": \"%s\", \"friendly\": %s}%s\n"),
			K.Id, *K.AttackerRu.Replace(TEXT("\""), TEXT("'")), *K.WeaponTag.Replace(TEXT("\""), TEXT("'")),
			*K.BadgeRu.Replace(TEXT("\""), TEXT("'")), *K.VictimRu.Replace(TEXT("\""), TEXT("'")),
			K.bFriendly ? TEXT("true") : TEXT("false"), (i + 1 < FullMatchKillFeedLog.Num()) ? TEXT(",") : TEXT(""));
	}
	KfJson += TEXT("  ]");

	const int32 PlTotalKills = PlayerPawn.IsValid() ? PlayerPawn->GetPlayerKills() : 0;
	const int32 HEg = FpvSys.GetTotalHunterHitsOnPlayer() + FpvSys.GetTotalHunterShotByPlayer();
	const int32 HRes = HEg + FpvSys.GetTotalHunterLostToBotAA();
	const float HPct = (HRes > 0) ? (100.f * static_cast<float>(HEg) / static_cast<float>(HRes)) : 0.f;
	const FString Out = FString::Printf(
		TEXT("{\n  \"final\": %s,\n  \"sim_time_s\": %.1f,\n  \"avg_fps\": %.2f,\n  \"live_fps\": %.2f,\n  \"live_frame_ms\": %.2f,\n  \"five_min_result\": {\"soldiers_alive\": %d, \"aa_alive\": %d, \"destroyed_pct\": %.1f, \"target_80pct_met\": %s},\n  \"summary\": {\n    \"soldiers_alive\": %d,\n    \"aa_alive\": %d,\n    \"stugna_alive\": %d,\n    \"destroyed_pct\": %.1f,\n    \"six_apt_breaches\": %d,\n    \"collapsed_sections\": %d,\n    \"arty_impacts\": %d,\n    \"mothership_ppo\": {\"loaded\": %s, \"times_shot_down\": %d, \"arty_strikes_called\": %d, \"fpv_salvos_launched\": %d, \"fpv_drones_launched\": %d, \"fpv_kills\": %d, \"fpv_lost_to_aa\": %d, \"retreat_stealth_s\": %.1f, \"player_spotted_times\": %d, \"player_visible_s\": %.1f},\n    \"hunter_ppo\": {\"loaded\": %s, \"hunters_launched\": %d, \"hits_on_player\": %d, \"shot_by_player\": %d, \"lost_to_bot_aa\": %d, \"player_engagement_pct\": %.2f, \"stair_transitions\": %d, \"rooms_checked\": %d},\n    \"air_defense\": {\"flares_launched\": %d, \"aa_shots_fired\": %d, \"aa_reloads_completed\": %d, \"aa_hits_on_mothership\": %d, \"aa_hits_on_fpv\": %d, \"pickup_relocations\": %d},\n    \"infantry_alife\": {\"ak_shots_fired\": %d, \"alife_relocations\": %d, \"alife_patrol_moves\": %d},\n    \"player\": {\"total_kills\": %d, \"fpv_kills\": %d, \"mothership_kills\": %d, \"spotted_by_mothership_times\": %d, \"visible_to_mothership_s\": %.1f, \"hunter_fpv_quota\": %d, \"hunter_fpv_launched\": %d, \"hunter_fpv_building_searches\": %d, \"hunter_fpv_indoor_entries\": %d, \"hunter_fpv_visual_locks\": %d, \"hunter_fpv_hits_on_player\": %d}\n  },\n  \"per_second\": %s,\n  \"kill_feed_events\": %s\n}\n"),
		bFinal ? TEXT("true") : TEXT("false"), SimTime, MeanFps, LiveFPS, LiveFrameMs,
		FiveMinSoldiersAlive, FiveMinAAAlive, FiveMinDestroyedPct, (FiveMinDestroyedPct >= 80.f) ? TEXT("true") : TEXT("false"),
		SA, AA, Stg, Dpct, SixAptBreachCount, CollapsedSectionCount, TotalArtyImpacts,
		MothershipSys.IsPpoLoaded() ? TEXT("true") : TEXT("false"), MothershipSys.GetTimesShotDown(), MothershipSys.GetArtyStrikesCalled(), MothershipSys.GetFpvSalvosLaunched(),
		FpvSys.GetTotalLaunched(), FpvSys.GetTotalKills(), FpvSys.GetTotalLostToAA(), MothershipSys.GetRetreatStealthS(),
		MothershipSys.GetPlayerSpottedCount(), MothershipSys.GetPlayerVisibleTotalS(),
		FpvSys.IsHunterPpoLoaded() ? TEXT("true") : TEXT("false"), FpvSys.GetTotalHuntersLaunched(), FpvSys.GetTotalHunterHitsOnPlayer(), FpvSys.GetTotalHunterShotByPlayer(), FpvSys.GetTotalHunterLostToBotAA(), HPct, FpvSys.GetTotalHunterStairTransitions(), FpvSys.GetTotalHunterRoomsChecked(),
		AirDefenseSys.GetFlaresLaunched(), AirDefenseSys.GetAAShotsFired(), AirDefenseSys.GetAAReloadsCompleted(), AirDefenseSys.GetAAHitsOnMothership(), AirDefenseSys.GetAAHitsOnFpv(), AirDefenseSys.GetPickupRelocations(),
		InfantrySys.GetAKShotsFired(), InfantrySys.GetALifeRelocations(), InfantrySys.GetALifePatrolMoves(),
		PlTotalKills, FpvSys.GetPlayerShotDownCount(), PlayerMothershipKills,
		MothershipSys.GetPlayerSpottedCount(), MothershipSys.GetPlayerVisibleTotalS(),
		Config.PlayerHunterFpvCount, FpvSys.GetTotalHuntersLaunched(), FpvSys.GetTotalHunterBuildingSearches(),
		FpvSys.GetTotalHunterIndoorEntries(), FpvSys.GetTotalHunterVisualLocks(), FpvSys.GetTotalHunterHitsOnPlayer(),
		*PerSecJson, *KfJson);

	FFileHelper::SaveStringToFile(Out, *FPaths::Combine(FPaths::ProjectSavedDir(), TEXT("last_match_report.json")), FFileHelper::EEncodingOptions::ForceUTF8WithoutBOM);
	const FString ExtDir = TEXT("c:/Users/123/Desktop/Наталья проф/pripyat_defense/match_reports");
	if (FPaths::DirectoryExists(ExtDir))
	{
		bVerifyMatchReportOk = FFileHelper::SaveStringToFile(Out, *(ExtDir + TEXT("/last_match_report.json")), FFileHelper::EEncodingOptions::ForceUTF8WithoutBOM);
		if (bFinal)
		{
			const FString TsName = FDateTime::Now().ToString(TEXT("match_%Y%m%d_%H%M%S.json"));
			FFileHelper::SaveStringToFile(Out, *(ExtDir + TEXT("/") + TsName), FFileHelper::EEncodingOptions::ForceUTF8WithoutBOM);
		}
	}
	else
	{
		bVerifyMatchReportOk = FFileHelper::SaveStringToFile(Out, *FPaths::Combine(FPaths::LaunchDir(), TEXT("match_reports/last_match_report.json")), FFileHelper::EEncodingOptions::ForceUTF8WithoutBOM);
	}
}

FVector APripyatP6CombatManager::GetPlayerWorldLoc() const
{
	return PlayerPawn.IsValid() ? PlayerPawn->GetActorLocation() : (Scenario.CityOffset + FVector(-8900.f, 24600.f, 0.f));
}

bool APripyatP6CombatManager::IsPlayerAliveAndCrouching(bool& bOutCrouching) const
{
	if (!PlayerPawn.IsValid() || PlayerPawn->IsDowned())
	{
		bOutCrouching = false;
		return false;
	}
	bOutCrouching = PlayerPawn->IsCrouched();
	return true;
}

void APripyatP6CombatManager::NotifyExplosionHotZone(const FVector& Loc, float RadiusCm, float DurationS)
{
	InfantrySys.NotifyExplosionHotZone(Loc, RadiusCm, DurationS);
	AirDefenseSys.NotifyExplosionHotZone(Loc, RadiusCm);
}

void APripyatP6CombatManager::AddKillFeedExternal(const FString& AttackerRu, const FString& WeaponTag, const FString& BadgeRu, const FString& VictimRu, bool bFriendly, bool bIsHVT, bool bTriggerChain)
{
	PushKillFeedEvent(AttackerRu, WeaponTag, BadgeRu, VictimRu, bFriendly, bIsHVT, bTriggerChain);
}

void APripyatP6CombatManager::SpawnAirBurstVFX(const FVector& Loc, float ScaleMul)
{
	SpawnArtilleryHEExplosion(Loc, FVector(0.f, 0.f, 1.f), FastGroundZ(Loc.X, Loc.Y), false, (ScaleMul > 0.8f) ? 6 : 2);
}

void APripyatP6CombatManager::UpdateSkeletalWarmHighlight(bool bEnableWarm, bool bIncludeVehicles)
{
	InfantrySys.SetSkeletalWarmHighlight(bEnableWarm);
	if (PlayerPawn.IsValid())
	{
		PlayerPawn->SetThirdPersonWarmHighlight(bEnableWarm);
	}
	(void)bIncludeVehicles;
}

void APripyatP6CombatManager::DetonateFpvWarhead(const FVector& ImpactLoc, const FVector& ImpactNorm, UPrimitiveComponent* HitComp, AActor* HitActor, const FVector& RayDir, int32 DroneId, const FString& AttackerRu)
{
	const float FloorZ = FastGroundZ(ImpactLoc.X, ImpactLoc.Y);
	SpawnArtilleryHEExplosion(ImpactLoc, ImpactNorm, FloorZ, HitComp != nullptr, 2);
	SpawnScorchDecal(ImpactLoc, ImpactNorm, 260.f);

	bool bBreached = false;
	if (UStaticMeshComponent* SMC = Cast<UStaticMeshComponent>(HitComp))
	{
		if (FMath::Abs(ImpactNorm.Z) < 0.62f)
		{
			const float HW = 82.f;
			const float BZ = FMath::Max(ImpactLoc.Z - 115.f, FloorZ + 3.f);
			const FVector4 HoleVec(ImpactLoc.X, ImpactLoc.Y, BZ, HW);
			if (ApplyHoleToComp(SMC, HoleVec))
			{
				bBreached = true;
				BreachedHoles.Add(HoleVec);
				if (PoolArchRims.Num() > 0)
				{
					if (AStaticMeshActor* Rim = PoolArchRims[CursorArchRim % PoolArchRims.Num()].Get())
					{
						++CursorArchRim;
						const float YawD = FMath::RadiansToDegrees(FMath::Atan2(ImpactNorm.Y, ImpactNorm.X));
						Rim->SetActorLocationAndRotation(FVector(ImpactLoc.X - ImpactNorm.X * 8.f, ImpactLoc.Y - ImpactNorm.Y * 8.f, BZ), FRotator(0.f, YawD, 0.f));
						SetPoolActorVisible(Rim, true);
					}
				}
				const FString BK = FindBuildingKeyForHit(HitActor, ImpactLoc);
				if (!BK.IsEmpty())
				{
					UncullWingInteriors(BK, 1, BZ - 120.f, BZ + 300.f);
					UncullWingInteriors(BK, 2, BZ - 120.f, BZ + 300.f);
				}
			}
		}
	}
	if (!bBreached && HitComp != nullptr)
	{
		MakeBuildingCrater(ImpactLoc, ImpactNorm, 310.f);
	}

	const float DistM = FVector::Dist(ImpactLoc, GetPlayerWorldLoc()) * 0.01f;
	const float Delay = FMath::Clamp(DistM / 343.f, 0.f, 1.5f);
	ScheduleSound3D((DroneId % 2 == 0) ? TEXT("fpv_bldg_blast_1") : TEXT("fpv_bldg_blast_2"), ImpactLoc, Delay, 1.05f);
	if (PlayerPawn.IsValid())
	{
		PlayerPawn->TriggerArtilleryBlastShake(ImpactLoc, 2, bBreached);
		if (DistM <= 8.5f && !PlayerPawn->IsDowned())
		{
			const float PDmg = 46.f * FMath::Clamp(1.1f - DistM / 8.5f, 0.2f, 1.0f);
			PlayerPawn->ApplyIncomingDamage(PDmg, ImpactLoc, TEXT("FPV ПГ-7ВЛ"));
		}
	}
	NotifyExplosionHotZone(ImpactLoc, Config.HotZoneRadiusM * 100.f, Config.HotZoneDurationS);

	int32 Kills = 0;
	for (FP6GarrisonUnit& U : Scenario.Units)
	{
		if (!U.bAlive || U.Cls == TEXT("stugna_p")) continue;
		const float D = FVector::Dist(U.SpawnLoc, ImpactLoc);
		if (D <= 1050.f)
		{
			U.SuppressedUntil = FMath::Max(U.SuppressedUntil, SimTime + 12.f);
		}
		if (D <= 750.f)
		{
			const float DistUnitM = D * 0.01f;
			const float Dmg = (DistUnitM <= 2.8f) ? 360.f : FMath::Max(38.f, 118.f - (DistUnitM - 2.8f) * 16.f);
			U.HP -= Dmg;
			if (U.HP <= 0.f)
			{
				++Kills;
				const bool bCook = (U.Cls == TEXT("pickup_aa") || U.Cls == TEXT("aa_system"));
				const FString Badge = bBreached ? TEXT("ПГ-7ВЛ+ПРОЛОМ") : (bCook ? TEXT("ПГ-7ВЛ+БК") : TEXT("ПГ-7ВЛ"));
				NeutralizeUnit(U, FString::Printf(TEXT("%s #%d"), *AttackerRu, DroneId), TEXT("fpv_pg7"), Badge, true);
			}
			else if (U.Cls == TEXT("soldier"))
			{
				InfantrySys.NotifyUnitDamaged(U.Id, false);
			}
		}
	}
	FpvSys.IncrementFpvKills(Kills);
}

void APripyatP6CombatManager::TickFullAutoVerify(float Dt)
{
	AutoVerifyTimer -= Dt;
	if (!PlayerPawn.IsValid()) return;

	auto GrabShot = [&](const FString& FileName)
	{
		PendingShotPath = FString(TEXT("C:/Users/123/.gemini/antigravity/brain/b359da5a-027c-4696-939b-3e31945ac864/")) + FileName;
		FScreenshotRequest::RequestScreenshot(true);
	};

	if (AutoVerifyStep == 0 && AutoVerifyTimer <= 0.f)
	{
		// Step 1: Wait ~4.5 s for Northern Entry dispersal & AA gunner setup, move to open sky courtyard & aim at res_78
		UWorld* W = GetWorldSafe();
		FCollisionQueryParams SkyQP(SCENE_QUERY_STAT(P6VerifySky), false);
		SkyQP.AddIgnoredActor(PlayerPawn.Get());
		SkyQP.AddIgnoredActors(PlayerIgnoreActors);
		FVector OpenLoc = PlayerPawn->GetActorLocation();
		auto HasClearSky = [&](const FVector& Cand) -> bool
		{
			FHitResult SkyHit;
			return !W || !W->LineTraceSingleByChannel(SkyHit, Cand + FVector(0.f, 0.f, 175.f), Cand + FVector(0.f, 0.f, 14000.f), ECC_Visibility, SkyQP);
		};
		if (!HasClearSky(OpenLoc))
		{
			for (const FP6PlayerSpawnSpot& Sp : GetPlayerSpawns())
			{
				const FVector Cand(Sp.Loc.X, Sp.Loc.Y, FastGroundZ(Sp.Loc.X, Sp.Loc.Y));
				if (HasClearSky(Cand))
				{
					OpenLoc = Cand;
					break;
				}
			}
			if (!HasClearSky(OpenLoc) && Scenario.Buildings.Contains(TEXT("res_78")))
			{
				const FVector BC = Scenario.Buildings[TEXT("res_78")].CenterWorld;
				for (int32 k = 0; k < 4; ++k)
				{
					const float Ax = BC.X + ((k % 2 == 0) ? -3200.f : 3200.f);
					const float Ay = BC.Y + ((k < 2) ? -3200.f : 3200.f);
					const FVector Cand(Ax, Ay, FastGroundZ(Ax, Ay));
					if (HasClearSky(Cand))
					{
						OpenLoc = Cand;
						break;
					}
				}
			}
		}
		const FVector AimRes = Scenario.Buildings.Contains(TEXT("res_78"))
			? (Scenario.Buildings[TEXT("res_78")].CenterWorld + FVector(0.f, 0.f, 700.f))
			: (OpenLoc + PlayerPawn->GetActorForwardVector() * 4800.f);
		FRotator AimR = (AimRes - (OpenLoc + FVector(0.f, 0.f, 168.f))).Rotation();
		AimR.Pitch = 4.0f;
		PlayerPawn->ForcePoseAndTarget(OpenLoc, AimR);
		AutoVerifyStep = 1;
		AutoVerifyTimer = 3.5f;
	}
	else if (AutoVerifyStep == 1 && AutoVerifyTimer <= 0.f)
	{
		GrabShot(TEXT("native_full_01_alife_dispersal_ppo_hud.png"));
		// Step 2: Move Mothership to 630 m -> РСП-30 flare + AA tracer bursts + launch early FPV wave so it penetrates P6 by Step 5
		MothershipSys.ForceMoveToStandoff(630.f);
		MothershipSys.ForceAttackCycle(false);
		const FVector AimRes = Scenario.Buildings.Contains(TEXT("res_78"))
			? FVector(Scenario.Buildings[TEXT("res_78")].CenterWorld.X, Scenario.Buildings[TEXT("res_78")].CenterWorld.Y, Scenario.Buildings[TEXT("res_78")].RoofZWorld)
			: (PlayerPawn->GetActorLocation() + PlayerPawn->GetActorForwardVector() * 4800.f);
		ArtyCooldownLeftS = 0.f;
		RequestFireMission(AimRes, false); // Stage 0: 2 shells falling while looking at courtyard
		AutoVerifyStep = 2;
		AutoVerifyTimer = 4.0f;
	}
	else if (AutoVerifyStep == 2 && AutoVerifyTimer <= 0.f)
	{
		if (GEngine) GEngine->ForceGarbageCollection(true);
		const FVector LookPt = AirDefenseSys.HasActiveFlare() ? AirDefenseSys.GetActiveFlareLoc() : MothershipSys.GetWorldLoc();
		const FRotator LookR = (LookPt - (PlayerPawn->GetActorLocation() + FVector(0.f, 0.f, 168.f))).Rotation();
		PlayerPawn->ForcePoseAndTarget(PlayerPawn->GetActorLocation(), LookR);
		GrabShot(TEXT("native_full_02_rsp30_flare_aa_tracers.png"));
		// Step 3: Retreat Mothership to 805 m stealth, fire Stage 1+ D-30 barrage onto res_78 right in front of soldier
		MothershipSys.ForceMoveToStandoff(805.f);
		const FVector AimRes = Scenario.Buildings.Contains(TEXT("res_78"))
			? FVector(Scenario.Buildings[TEXT("res_78")].CenterWorld.X, Scenario.Buildings[TEXT("res_78")].CenterWorld.Y, Scenario.Buildings[TEXT("res_78")].RoofZWorld)
			: (PlayerPawn->GetActorLocation() + PlayerPawn->GetActorForwardVector() * 4800.f);
		ArtyCooldownLeftS = 0.f;
		RequestFireMission(AimRes, false);
		ArtyCooldownLeftS = 0.f;
		RequestFireMission(AimRes, true);
		AutoVerifyStep = 3;
		AutoVerifyTimer = 7.5f;
	}
	else if (AutoVerifyStep == 3 && AutoVerifyTimer <= 0.f)
	{
		// Simulate player shooting down 1 live FPV drone cleanly for kill-feed verification, then aim at remaining swarm
		if (FpvSys.GetActiveDrones().Num() > 0)
		{
			FpvSys.ApplyDamageToDrone(0, 80.f, true, TEXT("БОЕЦ (ВЫ)"), TEXT("АК-47"));
			PlayerPawn->IncrementPlayerKill();
		}
		if (FpvSys.GetActiveDrones().Num() > 0)
		{
			const FVector FpvLook = FpvSys.GetActiveDrones()[0].Quad.PosCm;
			const FRotator FpvR = (FpvLook - (PlayerPawn->GetActorLocation() + FVector(0.f, 0.f, 168.f))).Rotation();
			PlayerPawn->ForcePoseAndTarget(PlayerPawn->GetActorLocation(), FpvR);
		}
		GrabShot(TEXT("native_full_03_ppo_fpv_swarm_and_player_ak_kill.png"));
		AutoVerifyStep = 31;
		AutoVerifyTimer = 0.35f;
	}
	else if (AutoVerifyStep == 31 && AutoVerifyTimer <= 0.f)
	{
		// Step 4: Switch camera to [2] Recon Mothership at ~2.7x zoom + White-Hot FLIR aimed cleanly at P6
		PlayerPawn->SetCameraMode(EP6CameraMode::ReconMothership);
		for (int32 z = 0; z < 4; ++z) MothershipSys.AdjustZoom(+1);
		if (!MothershipSys.IsThermalFLIR()) MothershipSys.ToggleThermalFLIR();
		bVerifyFlirOk = MothershipSys.IsThermalFLIR();
		MothershipSys.AimGimbalAtP6Center();
		MothershipSys.UpdateOpticalDetectionsForVerify(1440, 900);
		VerifyReconAiBoxes = MothershipSys.GetOpticalBoxes().Num();
		AutoVerifyStep = 4;
		AutoVerifyTimer = 1.6f;
	}
	else if (AutoVerifyStep == 4 && AutoVerifyTimer <= 0.f)
	{
		MothershipSys.AimGimbalAtP6Center();
		MothershipSys.UpdateOpticalDetectionsForVerify(1440, 900);
		VerifyReconAiBoxes = FMath::Max(VerifyReconAiBoxes, MothershipSys.GetOpticalBoxes().Num());
		GrabShot(TEXT("native_full_04_recon_10x_flir_ai_boxes.png"));
		AutoVerifyStep = 41;
		AutoVerifyTimer = 0.35f;
	}
	else if (AutoVerifyStep == 41 && AutoVerifyTimer <= 0.f)
	{
		// Step 5: Switch to [3] 4:3 FPV Goggles + test [F6] toggle + heavy 11-shell barrage (early FPV wave is entering terminal dive!)
		if (MothershipSys.IsThermalFLIR()) MothershipSys.ToggleThermalFLIR();
		if (FpvSys.GetActiveDrones().Num() == 0) MothershipSys.LaunchPlayerFpvSalvo(nullptr);
		PlayerPawn->SetCameraMode(EP6CameraMode::FpvGoggles43);
		bVerifyGogglesOk = (PlayerPawn->GetCameraMode() == EP6CameraMode::FpvGoggles43);
		FpvSys.ToggleManualAcro();
		bVerifyF6AcroOk = FpvSys.IsManualAcro();
		FpvSys.ToggleManualAcro();
		const FVector AimRes = Scenario.Buildings.Contains(TEXT("res_78"))
			? FVector(Scenario.Buildings[TEXT("res_78")].CenterWorld.X, Scenario.Buildings[TEXT("res_78")].CenterWorld.Y, Scenario.Buildings[TEXT("res_78")].RoofZWorld)
			: (PlayerPawn->GetActorLocation() + PlayerPawn->GetActorForwardVector() * 4800.f);
		ArtyCooldownLeftS = 0.f;
		bHasLastAim = true;
		LastAimXY = FVector2D(AimRes.X, AimRes.Y);
		LastMissionTime = SimTime;
		LastStage = 1;
		BiasAlongM = 0.f;
		BiasCrossM = 0.f;
		RequestFireMission(AimRes, false); // Stage 2: 10-12 shells -> war fog + rapid 90% section collapse
		AutoVerifyStep = 5;
		AutoVerifyTimer = 5.0f;
	}
	else if (AutoVerifyStep == 5)
	{
		VerifyBarrageFpsSamples.Add(LiveFPS);
		if (AutoVerifyTimer <= 0.f)
		{
			if (!FpvSys.HasLiveGogglesDrone())
			{
				MothershipSys.LaunchPlayerFpvSalvo(nullptr);
				FpvSys.EnterGoggles(true, EP6CameraMode::SoldierAK47);
				PlayerPawn->SetCameraMode(EP6CameraMode::FpvGoggles43);
			}
			GrabShot(TEXT("native_full_05_fpv_goggles_43_acro_homing.png"));
			AutoVerifyStep = 51;
			AutoVerifyTimer = 14.0f; // Let remaining FPV drones finish 630m->0m dive onto P6 targets + run 2nd full GC purge
		}
	}
	else if (AutoVerifyStep == 51)
	{
		VerifyBarrageFpsSamples.Add(LiveFPS);
		if (AutoVerifyTimer <= 0.f)
		{
			if (GEngine) GEngine->ForceGarbageCollection(true);
			bVerifyGcPassed = true;
			BarrageFogHoldLeft = 0.f;
			BarrageFogTarget = 0.12f;
			BarrageFogAlpha = 0.12f;
			CrimsonHoldLeft = 0.f;
			CrimsonTarget = 0.10f;
			CrimsonAlpha = 0.10f;
			ApplyBarrageAtmosphere(false);
			PlayerPawn->SetCameraMode(EP6CameraMode::SoldierAK47);
			UpdateVisualPanoramaMode(false);
			if (const FP6WideBldgGeom* WG = WideBldgs.Find(TEXT("res_78")))
			{
				UWorld* ResW = GetWorldSafe();
				FCollisionQueryParams ViewQP(SCENE_QUERY_STAT(P6VerifyRes78View), false);
				ViewQP.AddIgnoredActor(PlayerPawn.Get());
				ViewQP.AddIgnoredActors(PlayerIgnoreActors);
				const FVector PerpDir(-FMath::Sin(WG->YawRad), FMath::Cos(WG->YawRad), 0.f);
				const FVector LongDir(FMath::Cos(WG->YawRad), FMath::Sin(WG->YawRad), 0.f);
				FVector BestCand = PlayerPawn->GetActorLocation();
				float BestFreeDist = -1.f;
				static const float Signs[] = { 1.f, -1.f };
				static const float Dists[] = { 5600.f, 4600.f, 6600.f };
				static const float Shifts[] = { 0.f, -1100.f, 1100.f };
				for (float Sign : Signs)
				{
					const FVector TargetPt = FVector(WG->CenterXY.X, WG->CenterXY.Y, WG->GroundZ + 950.f) + Sign * PerpDir * 1150.f;
					for (float Dist : Dists)
					{
						for (float Shift : Shifts)
						{
							const float CandX = WG->CenterXY.X + Sign * PerpDir.X * Dist + LongDir.X * Shift;
							const float CandY = WG->CenterXY.Y + Sign * PerpDir.Y * Dist + LongDir.Y * Shift;
							const FVector Cand(CandX, CandY, FastGroundZ(CandX, CandY));
							const FVector EyePt = Cand + FVector(0.f, 0.f, 168.f);
							FHitResult ViewHit;
							float FreeD = FVector::Dist(EyePt, TargetPt);
							if (ResW && ResW->LineTraceSingleByChannel(ViewHit, EyePt, TargetPt, ECC_Visibility, ViewQP))
							{
								FreeD = ViewHit.Distance;
							}
							if (FreeD > BestFreeDist)
							{
								BestFreeDist = FreeD;
								BestCand = Cand;
							}
						}
					}
				}
				const FVector ResLookPt(WG->CenterXY.X, WG->CenterXY.Y, WG->GroundZ + 850.f);
				const FRotator ResLookRot = (ResLookPt - (BestCand + FVector(0.f, 0.f, 168.f))).Rotation();
				PlayerPawn->ForcePoseAndTarget(BestCand, ResLookRot);
			}
			AutoVerifyStep = 52;
			AutoVerifyTimer = 0.65f;
		}
	}
	else if (AutoVerifyStep == 52 && AutoVerifyTimer <= 0.f)
	{
		GrabShot(TEXT("native_full_06_wide_section_collapse_res78.png"));
		AutoVerifyStep = 521;
		AutoVerifyTimer = 0.35f;
	}
	else if (AutoVerifyStep == 521 && AutoVerifyTimer <= 0.f)
	{
		const FP6WideBldgGeom* WG = WideBldgs.Find(TEXT("res_78"));
		if (!WG) WG = WideBldgs.Find(TEXT("res_70"));
		if (WG)
		{
			float Lx0 = 0.f, Lx1 = 0.f;
			GetWideSectionBoundsLocal(*WG, 0, Lx0, Lx1);
			const float MidLx = 0.5f * (Lx0 + Lx1);
			const float Cs = FMath::Cos(WG->YawRad);
			const float Sn = FMath::Sin(WG->YawRad);
			const FVector LongDir(Cs, Sn, 0.f);
			const FVector PerpDir(-Sn, Cs, 0.f);
			const FVector CorePt(WG->CenterXY.X + LongDir.X * MidLx, WG->CenterXY.Y + LongDir.Y * MidLx, WG->GroundZ + 145.f);

			UWorld* CloseW = GetWorldSafe();
			FCollisionQueryParams CloseQP(SCENE_QUERY_STAT(P6Verify4KCloseup), false);
			CloseQP.AddIgnoredActor(PlayerPawn.Get());
			CloseQP.AddIgnoredActors(PlayerIgnoreActors);
			CloseQP.AddIgnoredActors(WorldOnlyIgnoreActors);
			if (CloseW)
			{
				for (TActorIterator<AActor> It(CloseW); It; ++It)
				{
					AActor* Act = *It;
					if (!Act) continue;
					const FString ANm = Act->GetName();
					if (ANm.Contains(TEXT("Trees")) || ANm.Contains(TEXT("Grass")) || ANm.Contains(TEXT("Bush")))
					{
						CloseQP.AddIgnoredActor(Act);
					}
					else if (UStaticMeshComponent* SMC = Act->FindComponentByClass<UStaticMeshComponent>())
					{
						if (UStaticMesh* SM = SMC->GetStaticMesh())
						{
							const FString MNm = SM->GetName();
							if (MNm.Contains(TEXT("Tree")) || MNm.Contains(TEXT("Bush")) || MNm.Contains(TEXT("Grass")))
							{
								CloseQP.AddIgnoredActor(Act);
							}
						}
					}
				}
			}

			FVector CloseLoc = CorePt + PerpDir * 900.f;
			FRotator CloseRot = (-PerpDir).Rotation();
			float BestStandoffScore = -1.f;
			static const float SideSigns[] = { 1.f, -1.f };
			for (float SideSign : SideSigns)
			{
				const FVector StartPt = CorePt + PerpDir * (SideSign * 1200.f);
				FHitResult WallHit;
				if (CloseW && CloseW->LineTraceSingleByChannel(WallHit, StartPt, CorePt, ECC_Visibility, CloseQP))
				{
					const FVector OutNorm2D = FVector(WallHit.ImpactNormal.X, WallHit.ImpactNormal.Y, 0.f).GetSafeNormal();
					const FVector SafeOut = OutNorm2D.IsNearlyZero() ? (PerpDir * SideSign) : OutNorm2D;
					const FVector Tang2D(-SafeOut.Y, SafeOut.X, 0.f);
					const FVector ProbeEnd = WallHit.ImpactPoint + SafeOut * 340.f;
					FHitResult BackHit;
					float BackClear = 340.f;
					if (CloseW->LineTraceSingleByChannel(BackHit, WallHit.ImpactPoint + SafeOut * 10.f, ProbeEnd, ECC_Visibility, CloseQP))
					{
						BackClear = BackHit.Distance;
					}
					if (BackClear > BestStandoffScore)
					{
						BestStandoffScore = BackClear;
						const float CamOff = FMath::Clamp(BackClear - 25.f, 175.f, 255.f);
						const float Wx = WallHit.ImpactPoint.X + SafeOut.X * CamOff;
						const float Wy = WallHit.ImpactPoint.Y + SafeOut.Y * CamOff;
						CloseLoc = FVector(Wx, Wy, FastGroundZ(Wx, Wy));
						const FVector TangTowardMid = (FVector::DotProduct(Tang2D, -LongDir * FMath::Sign(MidLx)) >= 0.f) ? Tang2D : -Tang2D;
						const FVector WallLook = WallHit.ImpactPoint + TangTowardMid * 360.f - FVector(0.f, 0.f, 72.f);
						CloseRot = (WallLook - (CloseLoc + FVector(0.f, 0.f, 168.f))).Rotation();
					}
				}
			}
			PlayerPawn->ForcePoseAndTarget(CloseLoc, CloseRot);
		}
		UpdateVisualPanoramaMode(false);
		AutoVerifyStep = 53;
		AutoVerifyTimer = 0.65f;
	}
	else if (AutoVerifyStep == 53 && AutoVerifyTimer <= 0.f)
	{
		GrabShot(TEXT("native_full_07_4k_closeup_concrete_and_facade.png"));
		AutoVerifyStep = 531;
		AutoVerifyTimer = 0.35f;
	}
	else if (AutoVerifyStep == 531 && AutoVerifyTimer <= 0.f)
	{
		CrimsonHoldLeft = 0.f;
		CrimsonTarget = 0.12f;
		CrimsonAlpha = 0.12f;
		BarrageFogHoldLeft = 0.f;
		BarrageFogTarget = 0.f;
		BarrageFogAlpha = 0.f;
		ApplyBarrageAtmosphere(false);
		FVector RoofLoc;
		float RoofYaw = -87.4f;
		if (GetNineStoryRoofSpawn(RoofLoc, RoofYaw))
		{
			PlayerPawn->ForcePoseAndTarget(RoofLoc, FRotator(-5.5f, RoofYaw, 0.f));
		}
		UpdateVisualPanoramaMode(false);
		AutoVerifyStep = 54;
		AutoVerifyTimer = 1.0f;
	}
	else if (AutoVerifyStep == 54 && AutoVerifyTimer <= 0.f)
	{
		bVerifyPanoramaToggledOk = (bWholeCityPanoramaActive && FarCityPanoramaActors.Num() >= 200);
		VerifyRooftop6DistrictsFPS = LiveFPS;
		GrabShot(TEXT("native_full_08_rooftop_9story_all_6_districts_panorama.png"));
		GbPripyatAudioShuttingDown = true;
		ScheduledSounds.Reset();
		FpvSys.StopAllDroneAudio();
		MothershipSys.StopDroneAudio();
		if (AmbienceComp && IsValid(AmbienceComp))
		{
			AmbienceComp->Stop();
			AmbienceComp = nullptr;
		}
		AutoVerifyStep = 6;
		AutoVerifyTimer = 1.1f;
	}
	else if (AutoVerifyStep == 6 && AutoVerifyTimer <= 0.f)
	{
		bVerifyConfigReloadOk = ReloadConfigHot();
		WriteMatchReportJson(true);
		float SumF = 0.f;
		for (float V : VerifyBarrageFpsSamples) SumF += V;
		const float MeanF = VerifyBarrageFpsSamples.Num() > 0 ? (SumF / static_cast<float>(VerifyBarrageFpsSamples.Num())) : AvgFPS;
		const bool bDistinctWeaponSfxOk = Sounds.Contains(TEXT("aa_pickup_close"))
			&& Sounds.Contains(TEXT("aa_zu23_close"))
			&& Sounds.Contains(TEXT("aa_vulcan_close"))
			&& Sounds.Contains(TEXT("ak_npc_close"))
			&& Sounds.Contains(TEXT("fpv_terrifying_loop"))
			&& Sounds.Contains(TEXT("mothership_heavy_loop"));

		const FString OutV = FString::Printf(
			TEXT("{\n  \"ppo_loaded\": %s,\n  \"gc_stress_passed\": %s,\n  \"visible_falling_shells\": %d,\n  \"alife_moving_agents\": %d,\n  \"flares_launched\": %d,\n  \"aa_tracers_fired\": %d,\n  \"fpv_launched\": %d,\n  \"fpv_kills\": %d,\n  \"player_fpv_kills\": %d,\n  \"recon_ai_boxes\": %d,\n  \"flir_toggled_ok\": %s,\n  \"goggles_43_ok\": %s,\n  \"f6_acro_toggle_ok\": %s,\n  \"six_apt_breaches\": %d,\n  \"collapsed_sections\": %d,\n  \"tree_shake_events\": %d,\n  \"fallen_leaves_on_ground\": %d,\n  \"fpv_audio_voices_peak\": %d,\n  \"mothership_audio_ok\": %s,\n  \"distinct_weapon_sfx_ok\": %s,\n  \"panorama_6districts_ok\": %s,\n  \"far_city_actors\": %d,\n  \"rooftop_6districts_fps\": %.2f,\n  \"crimson_peak\": %.3f,\n  \"fog_peak\": %.3f,\n  \"config_reload_ok\": %s,\n  \"match_report_written\": %s,\n  \"avg_fps\": %.2f,\n  \"live_frame_ms\": %.2f\n}\n"),
			MothershipSys.IsPpoLoaded() ? TEXT("true") : TEXT("false"),
			bVerifyGcPassed ? TEXT("true") : TEXT("false"),
			VerifyVisibleFallingShells,
			VerifyMaxMovingAgents,
			AirDefenseSys.GetFlaresLaunched(),
			AirDefenseSys.GetAAShotsFired() + InfantrySys.GetAKShotsFired(),
			FpvSys.GetTotalLaunched(),
			FpvSys.GetTotalKills(),
			FpvSys.GetPlayerShotDownCount(),
			VerifyReconAiBoxes,
			bVerifyFlirOk ? TEXT("true") : TEXT("false"),
			bVerifyGogglesOk ? TEXT("true") : TEXT("false"),
			bVerifyF6AcroOk ? TEXT("true") : TEXT("false"),
			SixAptBreachCount,
			CollapsedSectionCount,
			TreeShakeEventsCount,
			FallenLeavesOnGroundCount,
			VerifyPeakFpvAudioVoices,
			bVerifyMothershipAudioOk ? TEXT("true") : TEXT("false"),
			bDistinctWeaponSfxOk ? TEXT("true") : TEXT("false"),
			bVerifyPanoramaToggledOk ? TEXT("true") : TEXT("false"),
			FarCityPanoramaActors.Num(),
			VerifyRooftop6DistrictsFPS,
			VerifyCrimsonPeak,
			VerifyFogPeak,
			bVerifyConfigReloadOk ? TEXT("true") : TEXT("false"),
			bVerifyMatchReportOk ? TEXT("true") : TEXT("false"),
			MeanF,
			LiveFrameMs);

		FFileHelper::SaveStringToFile(OutV, TEXT("C:/Users/123/.gemini/antigravity/brain/b359da5a-027c-4696-939b-3e31945ac864/scratch/native_full_cpp_verify.json"), FFileHelper::EEncodingOptions::ForceUTF8WithoutBOM);
		FGenericPlatformMisc::RequestExit(false);
		AutoVerifyStep = 7;
	}
}

void APripyatP6CombatManager::TickCaptureMothershipPlayerView(float Dt)
{
	AutoVerifyTimer -= Dt;
	if (!PlayerPawn.IsValid()) return;

	auto GrabShot = [&](const FString& FileName)
	{
		PendingShotPath = FString(TEXT("C:/Users/123/.gemini/antigravity/brain/b359da5a-027c-4696-939b-3e31945ac864/")) + FileName;
		FScreenshotRequest::RequestScreenshot(true);
	};

	if (AutoVerifyStep == 0 && AutoVerifyTimer <= 0.f)
	{
		UWorld* W = GetWorldSafe();
		FCollisionQueryParams SightQP(SCENE_QUERY_STAT(P6CaptureMothershipPlayerSight), false);
		SightQP.AddIgnoredActor(PlayerPawn.Get());

		TArray<FVector> PlayerCands;
		auto AddCandXY = [&](float X, float Y)
		{
			const float Z = FastGroundZ(X, Y);
			if (Z > -250.f) PlayerCands.Add(FVector(X, Y, Z));
		};
		for (const FP6RoadSpot& R : Scenario.PickupRoadSpots)
		{
			AddCandXY(R.Loc.X + 420.f, R.Loc.Y + 420.f);
			AddCandXY(R.Loc.X - 420.f, R.Loc.Y - 420.f);
		}
		AddCandXY(PlayerPawn->GetActorLocation().X, PlayerPawn->GetActorLocation().Y);
		for (const FP6PlayerSpawnSpot& Sp : GetPlayerSpawns())
		{
			AddCandXY(Sp.Loc.X, Sp.Loc.Y);
		}
		static const TCHAR* AnchorKeys[] = { TEXT("res_78"), TEXT("universam"), TEXT("svetlyachok"), TEXT("himchistka"), TEXT("res_81a"), TEXT("res_92a") };
		static const float Offsets[][2] = {
			{0.f, 2600.f}, {0.f, -2600.f}, {2600.f, 0.f}, {-2600.f, 0.f},
			{2200.f, 2200.f}, {-2200.f, 2200.f}, {2200.f, -2200.f}, {-2200.f, -2200.f},
			{0.f, 4000.f}, {0.f, -4000.f}, {4000.f, 0.f}, {-4000.f, 0.f}
		};
		for (const TCHAR* AK : AnchorKeys)
		{
			if (const FP6BuildingDesc* B = Scenario.Buildings.Find(AK))
			{
				for (const auto& O : Offsets)
				{
					AddCandXY(B->CenterWorld.X + O[0], B->CenterWorld.Y + O[1]);
				}
			}
		}

		FVector BestPlayerLoc = PlayerPawn->GetActorLocation();
		FVector BestDroneLoc = BestPlayerLoc + FVector(-26000.f, -18000.f, 16500.f);
		float BestScore = -1e9f;
		int32 PhysFreePairs = 0;

		static const float CandR2D[] = { 33000.f, 42000.f };
		static const float CandAgl[] = { 15500.f, 19500.f };

		for (const FVector& PCand : PlayerCands)
		{
			bool bInsideBuilding = false;
			for (const auto& Kv : Scenario.Buildings)
			{
				const FP6BuildingDesc& B = Kv.Value;
				if (PCand.X >= B.BoxMin.X - 240.f && PCand.X <= B.BoxMax.X + 240.f &&
					PCand.Y >= B.BoxMin.Y - 240.f && PCand.Y <= B.BoxMax.Y + 240.f)
				{
					bInsideBuilding = true;
					break;
				}
			}
			if (bInsideBuilding) continue;

			for (float R2D : CandR2D)
			{
				for (float AglZ : CandAgl)
				{
					for (int32 AzDeg = 0; AzDeg < 360; AzDeg += 20)
					{
						const float Rad = FMath::DegreesToRadians(static_cast<float>(AzDeg));
						const float Dx = PCand.X + FMath::Cos(Rad) * R2D;
						const float Dy = PCand.Y + FMath::Sin(Rad) * R2D;
						const float Dz = FastGroundZ(Dx, Dy) + AglZ;
						const FVector DCand(Dx, Dy, Dz);

						const FVector ToP = PCand + FVector(0.f, 0.f, 100.f) - DCand;
						const FVector Right2D = FVector(-ToP.Y, ToP.X, 0.f).GetSafeNormal();

						const FVector CheckPts[5] = {
							PCand + FVector(0.f, 0.f, 25.f),
							PCand + FVector(0.f, 0.f, 75.f),
							PCand + FVector(0.f, 0.f, 125.f),
							PCand + FVector(0.f, 0.f, 172.f) + Right2D * 35.f,
							PCand + FVector(0.f, 0.f, 100.f) - Right2D * 35.f
						};
						bool bPhysBlocked = false;
						FHitResult Hit;
						for (const FVector& Pt : CheckPts)
						{
							if (W && W->LineTraceSingleByChannel(Hit, DCand, Pt, ECC_Visibility, SightQP))
							{
								bPhysBlocked = true;
								break;
							}
						}
						if (bPhysBlocked) continue;
						++PhysFreePairs;

						int32 FoliageHits = 0;
						const FVector TargetMid = PCand + FVector(0.f, 0.f, 115.f);
						for (const FP6FoliageCanopyNode& Node : CanopyNodes)
						{
							if (FMath::PointDistToSegment(Node.CanopyCenter, DCand, TargetMid) <= (Node.RadiusCm + 90.f))
							{
								++FoliageHits;
								if (FoliageHits >= 4) break;
							}
						}

						const FVector SightDir = (TargetMid - DCand).GetSafeNormal();
						int32 NearbyVisibleUnits = 0;
						for (const FP6GarrisonUnit& U : Scenario.Units)
						{
							if (!U.bAlive || U.Cls == TEXT("stugna_p")) continue;
							const FVector ToU = (U.SpawnLoc + FVector(0.f, 0.f, 90.f) - DCand).GetSafeNormal();
							if (FVector::DotProduct(SightDir, ToU) >= 0.990f) // ~8 deg cone
							{
								++NearbyVisibleUnits;
							}
						}
						const float Score = 100.f - static_cast<float>(FoliageHits) * 35.f + FMath::Min(5, NearbyVisibleUnits) * 8.f + ((R2D < 36000.f) ? 6.f : 0.f);
						if (Score > BestScore)
						{
							BestScore = Score;
							BestPlayerLoc = PCand;
							BestDroneLoc = DCand;
						}
					}
					if (BestScore >= 122.f) break;
				}
				if (BestScore >= 122.f) break;
			}
			if (BestScore >= 122.f) break;
		}

		// Face the soldier toward the Mothership with raised AK-47
		FRotator SoldierAim = (BestDroneLoc - (BestPlayerLoc + FVector(0.f, 0.f, 168.f))).Rotation();
		SoldierAim.Pitch = 16.f;
		PlayerPawn->ForcePoseAndTarget(BestPlayerLoc, SoldierAim);
		PlayerPawn->SetCameraMode(EP6CameraMode::ReconMothership);

		// Slight ~0.45 deg gimbal offset right & slightly down so center dot sits beside the player rather than over the soldier mesh
		const FVector PlayerMid = BestPlayerLoc + FVector(0.f, 0.f, 95.f);
		const FRotator ExactR = (PlayerMid - BestDroneLoc).Rotation();
		const FRotator OffsetR(ExactR.Pitch - 0.35f, ExactR.Yaw + 0.55f, 0.f);
		const FVector LookPt = BestDroneLoc + OffsetR.Vector() * FVector::Dist(BestDroneLoc, PlayerMid);

		if (MothershipSys.IsThermalFLIR()) MothershipSys.ToggleThermalFLIR();
		MothershipSys.SetPoseForReconCapture(BestDroneLoc, LookPt, 9.5f);
		UpdateSkeletalWarmHighlight(false, true);
		MothershipSys.UpdateOpticalDetectionsForVerify(1600, 900);

		AutoVerifyStep = 1;
		AutoVerifyTimer = 1.1f;
	}
	else if (AutoVerifyStep == 1 && AutoVerifyTimer <= 0.f)
	{
		MothershipSys.UpdateOpticalDetectionsForVerify(1600, 900);
		GrabShot(TEXT("mothership_hud_sees_player_day_4k.png"));
		AutoVerifyStep = 2;
		AutoVerifyTimer = 0.6f;
	}
	else if (AutoVerifyStep == 2 && AutoVerifyTimer <= 0.f)
	{
		if (!MothershipSys.IsThermalFLIR()) MothershipSys.ToggleThermalFLIR();
		UpdateSkeletalWarmHighlight(true, true);
		MothershipSys.UpdateOpticalDetectionsForVerify(1600, 900);
		AutoVerifyStep = 3;
		AutoVerifyTimer = 0.9f;
	}
	else if (AutoVerifyStep == 3 && AutoVerifyTimer <= 0.f)
	{
		MothershipSys.UpdateOpticalDetectionsForVerify(1600, 900);
		GrabShot(TEXT("mothership_hud_sees_player_flir_thermal.png"));
		AutoVerifyStep = 4;
		AutoVerifyTimer = 0.7f;
	}
	else if (AutoVerifyStep == 4 && AutoVerifyTimer <= 0.f)
	{
		bool bPlayerBoxPresent = false;
		bool bPlayerAiLocked = false;
		float PlayerDistM = 0.f;
		for (const FP6OpticalBox& B : MothershipSys.GetOpticalBoxes())
		{
			if (B.bIsPlayer)
			{
				bPlayerBoxPresent = true;
				bPlayerAiLocked = B.bAiSensorLocked;
				PlayerDistM = B.DistM;
				break;
			}
		}
		const FString JsonOut = FString::Printf(
			TEXT("{\n  \"player_box_present\": %s,\n  \"player_ai_locked\": %s,\n  \"player_dist_m\": %.2f,\n  \"zoom\": %.2f,\n  \"optical_boxes_total\": %d,\n  \"live_fps\": %.2f\n}\n"),
			bPlayerBoxPresent ? TEXT("true") : TEXT("false"),
			bPlayerAiLocked ? TEXT("true") : TEXT("false"),
			PlayerDistM,
			MothershipSys.GetCurZoom(),
			MothershipSys.GetOpticalBoxes().Num(),
			LiveFPS);
		FFileHelper::SaveStringToFile(JsonOut, TEXT("C:/Users/123/.gemini/antigravity/brain/b359da5a-027c-4696-939b-3e31945ac864/scratch/mothership_player_hud_verify.json"), FFileHelper::EEncodingOptions::ForceUTF8WithoutBOM);

		GbPripyatAudioShuttingDown = true;
		ScheduledSounds.Reset();
		FpvSys.StopAllDroneAudio();
		MothershipSys.StopDroneAudio();
		if (AmbienceComp && IsValid(AmbienceComp))
		{
			AmbienceComp->Stop();
			AmbienceComp = nullptr;
		}
		FGenericPlatformMisc::RequestExit(false);
		AutoVerifyStep = 5;
	}
}

void APripyatP6CombatManager::TickTestPlayerHuntAndSightings(float Dt)
{
	AutoVerifyTimer -= Dt;
	if (!PlayerPawn.IsValid()) return;

	static FVector SOpenPtA = FVector::ZeroVector;
	static FVector SOpenPtB = FVector::ZeroVector;
	static FVector SIndoorPt = FVector::ZeroVector;
	static FVector SBreachLookPt = FVector::ZeroVector;
	static FString SIndoorBKey;
	static bool SBSetupFound = false;
	static float SHuntPhaseT = 0.f;
	static TArray<float> SFpsSamples;

	auto GrabShot = [&](const FString& FileName)
	{
		PendingShotPath = FString(TEXT("C:/Users/123/.gemini/antigravity/brain/b359da5a-027c-4696-939b-3e31945ac864/")) + FileName;
		FScreenshotRequest::RequestScreenshot(true);
	};

	auto AimAtNearestHunterOrMothership = [&](const FVector& FallbackPt)
	{
		const FVector Eye = PlayerPawn->GetActorLocation() + FVector(0.f, 0.f, 168.f);
		FVector LookT = FallbackPt;
		float BestD2 = 1e18f;
		for (const FActiveFpvDrone& D : FpvSys.GetActiveDrones())
		{
			if (!D.bIsPlayerHunter) continue;
			const float D2 = FVector::DistSquared(Eye, D.Quad.PosCm);
			if (D2 < BestD2)
			{
				BestD2 = D2;
				LookT = D.Quad.PosCm;
			}
		}
		const FRotator R = (LookT - Eye).Rotation();
		PlayerPawn->ForcePoseAndTarget(PlayerPawn->GetActorLocation(), R);
	};

	if (AutoVerifyStep > 0 && AutoVerifyStep < 6)
	{
		SFpsSamples.Add(LiveFPS);
		SHuntPhaseT += Dt;
	}

	if (AutoVerifyStep == 0 && AutoVerifyTimer <= 0.f)
	{
		SFpsSamples.Reset();
		SHuntPhaseT = 0.f;
		MothershipSys.ForceMoveToStandoff(625.f);
		const FVector MLoc = MothershipSys.GetWorldLoc();
		const FVector P6C = Scenario.CityOffset + FVector(-9500.f, 23500.f, 0.f);
		const FVector MRel = MLoc - P6C;
		const float MRad0 = FMath::Atan2(MRel.Y, MRel.X);
		const FVector MLocRetreatA = P6C + FVector(FMath::Cos(MRad0 + 0.35f) * 80800.f, FMath::Sin(MRad0 + 0.35f) * 80800.f, 15200.f);
		const FVector MLocRetreatB = P6C + FVector(0.f, -85000.f, 15200.f);

		UWorld* W = GetWorldSafe();
		FCollisionQueryParams LosQP(SCENE_QUERY_STAT(P6HuntTestInit), false);
		LosQP.AddIgnoredActors(WorldOnlyIgnoreActors);
		LosQP.AddIgnoredActor(PlayerPawn.Get());

		auto HasMothershipLOS = [&](const FVector& Pt) -> bool
		{
			if (!W) return true;
			FHitResult Hit;
			return !W->LineTraceSingleByChannel(Hit, MLoc, Pt + FVector(0.f, 0.f, 145.f), ECC_Visibility, LosQP);
		};
		SBSetupFound = false;
		SBreachLookPt = FVector::ZeroVector;

		const FVector MLocT36 = P6C + FVector(FMath::Cos(MRad0 + 1.55f) * 80800.f, FMath::Sin(MRad0 + 1.55f) * 80800.f, 15200.f);
		auto HasSkySightingLOS = [&](const FVector& Pt, const FVector& SkyLoc) -> bool
		{
			if (!W) return true;
			FHitResult Hit;
			return !W->LineTraceSingleByChannel(Hit, SkyLoc, Pt + FVector(0.f, 0.f, 145.f), ECC_Visibility, LosQP);
		};

		auto InsideAnyBuilding = [&](const FVector& Pt, float PadCm = 250.f) -> bool
		{
			for (const auto& BKv : Scenario.Buildings)
			{
				const FP6BuildingDesc& BB = BKv.Value;
				if (Pt.X >= BB.BoxMin.X - PadCm && Pt.X <= BB.BoxMax.X + PadCm &&
					Pt.Y >= BB.BoxMin.Y - PadCm && Pt.Y <= BB.BoxMax.Y + PadCm)
				{
					return true;
				}
			}
			return false;
		};

		// Decoupled search: 1) Find genuine open street/courtyard spot visible to Mothership at Step 1 and Step 3/5
		TArray<FVector> StreetCands;
		auto AddStreetCand = [&](float X, float Y)
		{
			const FVector Cand(X, Y, FastGroundZ(X, Y));
			FString TmpBK;
			if (!InsideAnyBuilding(Cand, 350.f) && !IsPointUnderRoofOrIndoors(Cand, TmpBK))
			{
				StreetCands.Add(Cand);
			}
		};
		for (const FP6PlayerSpawnSpot& Sp : GetPlayerSpawns())
		{
			AddStreetCand(Sp.Loc.X, Sp.Loc.Y);
		}
		static const TCHAR* StreetAnchorKeys[] = { TEXT("res_78"), TEXT("universam"), TEXT("svetlyachok"), TEXT("himchistka"), TEXT("res_81a"), TEXT("res_92a"), TEXT("res_95"), TEXT("gastronom") };
		for (const TCHAR* K : StreetAnchorKeys)
		{
			const FP6BuildingDesc* B = Scenario.Buildings.Find(K);
			if (!B) continue;
			for (int32 Az = 0; Az < 360; Az += 30)
			{
				const float Rad = FMath::DegreesToRadians(static_cast<float>(Az));
				for (float R = 1400.f; R <= 7400.f; R += 850.f)
				{
					AddStreetCand(B->CenterWorld.X + FMath::Cos(Rad) * R, B->CenterWorld.Y + FMath::Sin(Rad) * R);
				}
			}
		}

		float BestOpenScore = -1e9f;
		FVector BestA = FVector::ZeroVector;
		FVector BestB = FVector::ZeroVector;
		for (const FVector& CandA : StreetCands)
		{
			const bool bLos1 = HasSkySightingLOS(CandA, MLoc);
			const bool bLosA = HasSkySightingLOS(CandA, MLocRetreatA);
			const bool bLos36 = HasSkySightingLOS(CandA, MLocT36);
			if (!bLos1 && !bLosA && !bLos36) continue;

			FVector NeighB = CandA;
			float BestBScore = -1e9f;
			for (int32 Az = 0; Az < 360; Az += 45)
			{
				const float Rad = FMath::DegreesToRadians(static_cast<float>(Az));
				const float Bx = CandA.X + FMath::Cos(Rad) * 950.f;
				const float By = CandA.Y + FMath::Sin(Rad) * 950.f;
				const FVector CandB(Bx, By, FastGroundZ(Bx, By));
				FString TmpB;
				if (InsideAnyBuilding(CandB, 350.f) || IsPointUnderRoofOrIndoors(CandB, TmpB)) continue;
				const float BS = (HasSkySightingLOS(CandB, MLocT36) ? 3.f : 0.f)
					+ (HasSkySightingLOS(CandB, MLoc) ? 2.f : 0.f)
					+ (HasSkySightingLOS(CandB, MLocRetreatA) ? 1.f : 0.f);
				if (BS > BestBScore)
				{
					BestBScore = BS;
					NeighB = CandB;
				}
			}
			if (BestBScore <= 0.f) continue;

			// Prefer spots near res_78 / P6 center that are visible across both initial and later orbit angles
			const float DistRes78 = Scenario.Buildings.Contains(TEXT("res_78"))
				? FVector::Dist2D(CandA, Scenario.Buildings[TEXT("res_78")].CenterWorld) * 0.0001f
				: 0.f;
			const float Score = (bLos1 ? 4.f : 0.f) + (bLosA ? 3.f : 0.f) + (bLos36 ? 4.f : 0.f) + BestBScore - DistRes78;
			if (Score > BestOpenScore)
			{
				BestOpenScore = Score;
				BestA = CandA;
				BestB = NeighB;
			}
		}

		// 2) Independently pick nearest multi-story building to BestA and punch a breached wall entrance into a roofed room
		static const TCHAR* SolidKeys[] = { TEXT("res_78"), TEXT("res_81a"), TEXT("res_92a"), TEXT("res_95"), TEXT("res_72"), TEXT("res_70"), TEXT("universam") };
		FVector FoundIndoor = FVector::ZeroVector;
		FString FoundBKey;
		if (BestOpenScore > 0.f)
		{
			TArray<TPair<float, const FP6BuildingDesc*>> SortedBldgs;
			for (const TCHAR* K : SolidKeys)
			{
				if (const FP6BuildingDesc* B = Scenario.Buildings.Find(K))
				{
					SortedBldgs.Add(TPair<float, const FP6BuildingDesc*>(FVector::DistSquared2D(BestA, B->CenterWorld), B));
				}
			}
			SortedBldgs.Sort([](const auto& X, const auto& Y) { return X.Key < Y.Key; });

			for (const auto& Entry : SortedBldgs)
			{
				const FP6BuildingDesc* B = Entry.Value;
				const float HalfSpan = FMath::Max(B->BoxMax.X - B->BoxMin.X, B->BoxMax.Y - B->BoxMin.Y) * 0.5f;
				const FVector ToOpen = (BestA - B->CenterWorld).GetSafeNormal2D();
				const float BaseAng = FMath::Atan2(ToOpen.Y, ToOpen.X);
				static const float AngOffs[] = { 0.f, 0.52f, -0.52f, 1.05f, -1.05f, 1.57f, -1.57f, 3.14f };
				for (float AO : AngOffs)
				{
					const float Ang = BaseAng + AO;
					const FVector DirOut(FMath::Cos(Ang), FMath::Sin(Ang), 0.f);
					const float OutR = HalfSpan + 480.f;
					const float SX = B->CenterWorld.X + DirOut.X * OutR;
					const float SY = B->CenterWorld.Y + DirOut.Y * OutR;
					const float GroundS = FastGroundZ(SX, SY);
					FVector TraceStart(SX, SY, GroundS + 125.f);
					const FVector TraceEnd(B->CenterWorld.X, B->CenterWorld.Y, GroundS + 125.f);
					const FVector InDir = (TraceEnd - TraceStart).GetSafeNormal2D();
					FCollisionQueryParams WallQP = LosQP;
					FHitResult WallHit;
					for (int32 Hop = 0; Hop < 5; ++Hop)
					{
						if (!W || !W->LineTraceSingleByChannel(WallHit, TraceStart, TraceEnd, ECC_Visibility, WallQP)) break;
						AActor* WA = WallHit.GetActor();
						const FString WN = WA ? WA->GetName() : FString();
						if (WN.Contains(TEXT("Tree")) || WN.Contains(TEXT("Bush")) || WN.Contains(TEXT("Foliage")) || WN.Contains(TEXT("Car")))
						{
							if (WA) WallQP.AddIgnoredActor(WA);
							TraceStart = WallHit.ImpactPoint + InDir * 45.f;
							continue;
						}
						const FVector TryIn = WallHit.ImpactPoint + InDir * 390.f;
						const FVector IndoorCand(TryIn.X, TryIn.Y, FastGroundZ(TryIn.X, TryIn.Y));
						FString InBK;
						if (IsPointUnderRoofOrIndoors(IndoorCand, InBK) && !HasMothershipLOS(IndoorCand))
						{
							if (UStaticMeshComponent* WallSMC = Cast<UStaticMeshComponent>(WallHit.GetComponent()))
							{
								const float FloorZ = FastGroundZ(WallHit.ImpactPoint.X, WallHit.ImpactPoint.Y);
								const FVector4 HoleVec(WallHit.ImpactPoint.X, WallHit.ImpactPoint.Y, FloorZ + 4.f, 165.f);
								if (ApplyHoleToComp(WallSMC, HoleVec))
								{
									BreachedHoles.Add(HoleVec);
								}
							}
							UncullBuildingInteriorsForKey(InBK);
							FoundIndoor = IndoorCand;
							FoundBKey = InBK;
							SBreachLookPt = WallHit.ImpactPoint + FVector(0.f, 0.f, 110.f);
							break;
						}
						break;
					}
					if (!FoundBKey.IsEmpty()) break;
				}
				if (!FoundBKey.IsEmpty()) break;
			}
		}

		if (BestOpenScore > 0.f && !FoundBKey.IsEmpty())
		{
			SOpenPtA = BestA;
			SOpenPtB = BestB;
			SIndoorPt = FoundIndoor;
			SIndoorBKey = FoundBKey;
			SBSetupFound = true;
		}
		else
		{
			SOpenPtA = (BestOpenScore > 0.f) ? BestA : PlayerPawn->GetActorLocation();
			SOpenPtB = (BestOpenScore > 0.f) ? BestB : (SOpenPtA + FVector(1200.f, 900.f, 0.f));
			SIndoorBKey = TEXT("res_78");
			SIndoorPt = Scenario.Buildings.Contains(TEXT("res_78"))
				? FVector(Scenario.Buildings[TEXT("res_78")].CenterWorld.X, Scenario.Buildings[TEXT("res_78")].CenterWorld.Y, FastGroundZ(Scenario.Buildings[TEXT("res_78")].CenterWorld.X, Scenario.Buildings[TEXT("res_78")].CenterWorld.Y))
				: SOpenPtA;
			SBreachLookPt = SOpenPtA + FVector(0.f, 0.f, 130.f);
			UncullBuildingInteriorsForKey(SIndoorBKey);
		}

		PlayerPawn->SetCameraMode(EP6CameraMode::SoldierAK47);
		const FRotator LookSky = (MLoc - (SOpenPtA + FVector(0.f, 0.f, 168.f))).Rotation();
		PlayerPawn->ForcePoseAndTarget(SOpenPtA, LookSky);
		AutoVerifyStep = 1;
		AutoVerifyTimer = 9.5f;
	}
	else if (AutoVerifyStep == 1)
	{
		// Phase 1: Walk across open courtyard #1 -> Mothership Sighting #1 + launches 3/3 Player-Hunter FPVs
		const float U = FMath::Clamp(SHuntPhaseT / 9.2f, 0.f, 1.f);
		const FVector CurP = FMath::Lerp(SOpenPtA, SOpenPtB, U * 0.45f);
		AimAtNearestHunterOrMothership(MothershipSys.GetWorldLoc());
		PlayerPawn->SetActorLocation(CurP);

		if (AutoVerifyTimer <= 0.f)
		{
			AimAtNearestHunterOrMothership(MothershipSys.GetWorldLoc());
			GrabShot(TEXT("hunter_test_01_mothership_spot_3_hunters.png"));
			// Enter building room to break Mothership LOS and make hunters search inside the building
			const FRotator LookDoor = (SBreachLookPt - (SIndoorPt + FVector(0.f, 0.f, 150.f))).Rotation();
			PlayerPawn->ForcePoseAndTarget(SIndoorPt, LookDoor);
			SHuntPhaseT = 0.f;
			AutoVerifyStep = 2;
			AutoVerifyTimer = 24.0f;
		}
	}
	else if (AutoVerifyStep == 2)
	{
		// Phase 2: Inside building room (LOS broken -> Sighting #1 closes, 3 hunters arrive, search outdoors & enter portals)
		AimAtNearestHunterOrMothership(SBreachLookPt);
		if (AutoVerifyTimer <= 0.f)
		{
			GrabShot(TEXT("hunter_test_02_hunters_searching_indoors.png"));
			// Shoot down 1 active hunter FPV with AK-47 to verify automatic replenishment back to 3/3
			for (int32 idx = 0; idx < FpvSys.GetActiveDrones().Num(); ++idx)
			{
				if (FpvSys.GetActiveDrones()[idx].bIsPlayerHunter)
				{
					FpvSys.ApplyDamageToDrone(idx, 90.f, true, TEXT("БОЕЦ (ВЫ)"), TEXT("АК-47"));
					PlayerPawn->IncrementPlayerKill();
					break;
				}
			}
			// Step out onto open courtyard #2
			PlayerPawn->ForcePoseAndTarget(SOpenPtB, (MothershipSys.GetWorldLoc() - (SOpenPtB + FVector(0.f, 0.f, 168.f))).Rotation());
			SHuntPhaseT = 0.f;
			AutoVerifyStep = 3;
			AutoVerifyTimer = 11.5f;
		}
	}
	else if (AutoVerifyStep == 3)
	{
		// Phase 3: Open courtyard #2 -> Mothership Sighting #2 + replenishment of downed hunter to 3/3
		const float U = FMath::Clamp(SHuntPhaseT / 11.0f, 0.f, 1.f);
		const FVector CurP = FMath::Lerp(SOpenPtB, SOpenPtA, U * 0.55f);
		AimAtNearestHunterOrMothership(MothershipSys.GetWorldLoc());
		PlayerPawn->SetActorLocation(CurP);
		if (AutoVerifyTimer <= 0.f)
		{
			// Duck back inside building for 4.8 s to close Sighting #2 cleanly (> 1.6 s debounce)
			PlayerPawn->ForcePoseAndTarget(SIndoorPt, (SOpenPtA - (SIndoorPt + FVector(0.f, 0.f, 150.f))).Rotation());
			SHuntPhaseT = 0.f;
			AutoVerifyStep = 4;
			AutoVerifyTimer = 4.8f;
		}
	}
	else if (AutoVerifyStep == 4)
	{
		if (AutoVerifyTimer <= 0.f)
		{
			// Final open exposure #3 -> Mothership Sighting #3 + outdoor hunter dive intercept
			PlayerPawn->ForcePoseAndTarget(SOpenPtA, (MothershipSys.GetWorldLoc() - (SOpenPtA + FVector(0.f, 0.f, 168.f))).Rotation());
			SHuntPhaseT = 0.f;
			AutoVerifyStep = 5;
			AutoVerifyTimer = 10.5f;
		}
	}
	else if (AutoVerifyStep == 5)
	{
		const float U = FMath::Clamp(SHuntPhaseT / 10.0f, 0.f, 1.f);
		const FVector CurP = FMath::Lerp(SOpenPtA, SOpenPtB, U * 0.65f);
		AimAtNearestHunterOrMothership(MothershipSys.GetWorldLoc());
		PlayerPawn->SetActorLocation(CurP);
		if (AutoVerifyTimer <= 0.f)
		{
			AimAtNearestHunterOrMothership(MothershipSys.GetWorldLoc());
			GrabShot(TEXT("hunter_test_03_outdoor_hunter_intercept.png"));
			AutoVerifyStep = 6;
			AutoVerifyTimer = 0.9f;
		}
	}
	else if (AutoVerifyStep == 6 && AutoVerifyTimer <= 0.f)
	{
		double SumF = 0.0;
		for (float V : SFpsSamples) SumF += static_cast<double>(V);
		const float MeanTestFPS = SFpsSamples.Num() > 0 ? static_cast<float>(SumF / static_cast<double>(SFpsSamples.Num())) : LiveFPS;

		const TArray<FP6PlayerSightingRecord>& Hist = MothershipSys.GetPlayerSightingHistory();
		FString HistJson = TEXT("[\n");
		for (int32 i = 0; i < Hist.Num(); ++i)
		{
			const FP6PlayerSightingRecord& R = Hist[i];
			const float Dur = FMath::Max(0.2f, R.EndTimeS - R.StartTimeS);
			HistJson += FString::Printf(
				TEXT("    {\"index\": %d, \"start_s\": %.1f, \"end_s\": %.1f, \"duration_s\": %.1f, \"start_dist_m\": %.1f, \"crouched\": %s}%s\n"),
				R.Index, R.StartTimeS, R.EndTimeS, Dur, R.StartDistM, R.bCrouched ? TEXT("true") : TEXT("false"),
				(i + 1 < Hist.Num()) ? TEXT(",") : TEXT(""));
		}
		HistJson += TEXT("  ]");

		const FString JsonOut = FString::Printf(
			TEXT("{\n  \"setup_found\": %s,\n  \"indoor_building\": \"%s\",\n  \"mothership_spotted_player_times\": %d,\n  \"mothership_player_visible_total_s\": %.1f,\n  \"sightings\": %s,\n  \"hunter_quota\": %d,\n  \"hunters_launched\": %d,\n  \"active_hunters_end\": %d,\n  \"hunter_outdoor_searches\": %d,\n  \"hunter_building_searches\": %d,\n  \"hunter_indoor_entries\": %d,\n  \"hunter_visual_locks\": %d,\n  \"hunter_hits_on_player\": %d,\n  \"player_fpv_kills\": %d,\n  \"avg_fps\": %.2f,\n  \"live_fps\": %.2f\n}\n"),
			SBSetupFound ? TEXT("true") : TEXT("false"),
			*SIndoorBKey,
			MothershipSys.GetPlayerSpottedCount(),
			MothershipSys.GetPlayerVisibleTotalS(),
			*HistJson,
			Config.PlayerHunterFpvCount,
			FpvSys.GetTotalHuntersLaunched(),
			FpvSys.GetActivePlayerHunterCount(),
			FpvSys.GetTotalHunterOutdoorSearches(),
			FpvSys.GetTotalHunterBuildingSearches(),
			FpvSys.GetTotalHunterIndoorEntries(),
			FpvSys.GetTotalHunterVisualLocks(),
			FpvSys.GetTotalHunterHitsOnPlayer(),
			FpvSys.GetPlayerShotDownCount(),
			MeanTestFPS,
			LiveFPS);

		FFileHelper::SaveStringToFile(JsonOut, TEXT("C:/Users/123/.gemini/antigravity/brain/b359da5a-027c-4696-939b-3e31945ac864/scratch/player_hunt_sighting_test.json"), FFileHelper::EEncodingOptions::ForceUTF8WithoutBOM);
		WriteMatchReportJson(true);

		GbPripyatAudioShuttingDown = true;
		ScheduledSounds.Reset();
		FpvSys.StopAllDroneAudio();
		MothershipSys.StopDroneAudio();
		if (AmbienceComp && IsValid(AmbienceComp))
		{
			AmbienceComp->Stop();
			AmbienceComp = nullptr;
		}
		FGenericPlatformMisc::RequestExit(false);
		AutoVerifyStep = 7;
	}
}

void APripyatP6CombatManager::TickDatasetCaptureSelfTest(float Dt)
{
	AutoVerifyTimer -= Dt;
	if (!PlayerPawn.IsValid()) return;
	static FString SSelfShotPath;

	if (AutoVerifyStep == 0 && AutoVerifyTimer <= 0.f)
	{
		FVector TourLoc = PlayerPawn->GetActorLocation();
		float TourYaw = -85.f;
		FString TourBanner;
		if (Scenario.Buildings.Contains(TEXT("res_78")))
		{
			const FP6BuildingDesc& B = Scenario.Buildings[TEXT("res_78")];
			const float Yr = FMath::DegreesToRadians(B.YawDeg + 90.f);
			const FVector OutDir(FMath::Cos(Yr), FMath::Sin(Yr), 0.f);
			const float X = B.CenterWorld.X + OutDir.X * 1950.f;
			const float Y = B.CenterWorld.Y + OutDir.Y * 1950.f;
			TourLoc = FVector(X, Y, FastGroundZ(X, Y) + 8.f);
			TourYaw = FMath::RadiansToDegrees(FMath::Atan2(B.CenterWorld.Y - Y, B.CenterWorld.X - X));
		}
		else
		{
			CycleDatasetTourBuilding(+1, TourLoc, TourYaw, TourBanner);
		}
		PlayerPawn->SetCameraMode(EP6CameraMode::SoldierAK47);
		PlayerPawn->ForcePoseAndTarget(TourLoc, FRotator(4.f, TourYaw, 0.f));
		AutoVerifyStep = 1;
		AutoVerifyTimer = 0.6f;
	}
	else if (AutoVerifyStep == 1 && AutoVerifyTimer <= 0.f)
	{
		const FString ExpectedStem = FString::Printf(TEXT("rgb_%04d"), DatasetNextIndex);
		SSelfShotPath = DatasetOutDir / (ExpectedStem + TEXT(".png"));
		RequestDatasetCaptureFrame();
		AutoVerifyStep = 2;
		AutoVerifyTimer = 1.2f;
	}
	else if (AutoVerifyStep == 2 && AutoVerifyTimer <= 0.f)
	{
		const FString MetaPath = FPaths::ChangeExtension(SSelfShotPath, TEXT("meta.json"));
		const bool bPngOk = FPaths::FileExists(SSelfShotPath);
		const int64 PngSize = bPngOk ? IFileManager::Get().FileSize(*SSelfShotPath) : 0;
		const bool bMetaOk = FPaths::FileExists(MetaPath);
		const FString ClassesPath = DatasetOutDir / TEXT("classes.txt");
		const bool bClassesOk = FPaths::FileExists(ClassesPath);

		FString Report = FString::Printf(
			TEXT("{\n  \"png_created\": %s,\n  \"png_bytes\": %lld,\n  \"meta_created\": %s,\n  \"classes_txt_exists\": %s,\n  \"building_count\": %d,\n  \"unculled_buildings\": %d,\n  \"avg_fps\": %.2f\n}\n"),
			bPngOk ? TEXT("true") : TEXT("false"),
			PngSize,
			bMetaOk ? TEXT("true") : TEXT("false"),
			bClassesOk ? TEXT("true") : TEXT("false"),
			Scenario.Buildings.Num(),
			FullyUnculledBuildings.Num(),
			AvgFPS);
		FFileHelper::SaveStringToFile(Report, TEXT("C:/Users/123/.gemini/antigravity/brain/b359da5a-027c-4696-939b-3e31945ac864/scratch/dataset_capture_selftest.json"), FFileHelper::EEncodingOptions::ForceUTF8WithoutBOM);

		// Clean temporary self-test frame so DatasetOutDir starts clean for the user
		if (bPngOk) IFileManager::Get().Delete(*SSelfShotPath);
		if (bMetaOk) IFileManager::Get().Delete(*MetaPath);

		GbPripyatAudioShuttingDown = true;
		ScheduledSounds.Reset();
		FpvSys.StopAllDroneAudio();
		MothershipSys.StopDroneAudio();
		FGenericPlatformMisc::RequestExit(false);
		AutoVerifyStep = 3;
	}
}

void APripyatP6CombatManager::TickTestHunterPPO80(float Dt)
{
	AutoVerifyTimer -= Dt;
	if (!PlayerPawn.IsValid()) return;

	static float STotalTestT = 0.f;
	static float SWaveElapsedT = 0.f;
	static float SAkBurstT = 0.f;
	static float SShotFlushWaitT = 0.f;
	static bool SShot1Taken = false;
	static bool SShot2Taken = false;
	static bool SWave1MovedIn = false;
	static bool SLeadInLaunched = false;
	static TArray<float> SFpsBuf;
	static TArray<FString> STimedOutLogs;

	if (SShotFlushWaitT > 0.f) SShotFlushWaitT = FMath::Max(0.f, SShotFlushWaitT - Dt);
	if (AutoVerifyStep > 0 && AutoVerifyStep <= 4)
	{
		STotalTestT += Dt;
		SWaveElapsedT += Dt;
		SAkBurstT += Dt;
		SFpsBuf.Add(LiveFPS);
	}

	auto GrabTestShotD = [&](const FString& FileName)
	{
		PendingShotPath = FString(TEXT("D:/drone_ai_demos/")) + FileName;
		SShotFlushWaitT = 0.35f;
		FScreenshotRequest::RequestScreenshot(true);
	};

	auto AimPlayerAtNearestHunter = [&](const FVector& FallbackPt)
	{
		const FVector Eye = PlayerPawn->GetActorLocation() + FVector(0.f, 0.f, 160.f);
		FVector LookT = FallbackPt;
		float BestD2 = 1e18f;
		for (const FActiveFpvDrone& D : FpvSys.GetActiveDrones())
		{
			if (!D.bIsPlayerHunter) continue;
			const float D2 = FVector::DistSquared(Eye, D.Quad.PosCm);
			if (D2 < BestD2)
			{
				BestD2 = D2;
				LookT = D.Quad.PosCm;
			}
		}
		PlayerPawn->ForcePoseAndTarget(PlayerPawn->GetActorLocation(), (LookT - Eye).Rotation());
	};

	auto TryPlayerReturnFire = [&]()
	{
		if (SAkBurstT < 0.55f) return;
		SAkBurstT = 0.f;
		UWorld* W = GetWorldSafe();
		const FVector Eye = PlayerPawn->GetActorLocation() + FVector(0.f, 0.f, 160.f);
		FCollisionQueryParams QP(SCENE_QUERY_STAT(P6Hunter80PlayerAK), false);
		QP.AddIgnoredActors(WorldOnlyIgnoreActors);
		QP.AddIgnoredActor(PlayerPawn.Get());

		const auto& Drones = FpvSys.GetActiveDrones();
		for (int32 i = 0; i < Drones.Num(); ++i)
		{
			if (!Drones[i].bIsPlayerHunter) continue;
			const float D2 = FVector::DistSquared(Eye, Drones[i].Quad.PosCm);
			if (D2 <= 2800.f * 2800.f)
			{
				FHitResult Hit;
				if (!W || !W->LineTraceSingleByChannel(Hit, Eye, Drones[i].Quad.PosCm, ECC_Visibility, QP))
				{
					if (FMath::FRand() <= 0.22f)
					{
						FpvSys.ApplyDamageToDrone(i, 66.f, true, TEXT("БОЕЦ (ВЫ)"), TEXT("АК-47"));
						PlayerPawn->IncrementPlayerKill();
					}
					break;
				}
			}
		}
	};

	auto SetWavePose = [&](const FString& BKey, int32 SwIdx, int32 FloorIdx, int32 RoomIdx, bool bOutdoorsStreet)
	{
		UncullAllComponentsForBuilding(BKey);
		FVector Ent, Land, Inter, RL, RR;
		FpvSys.ComputeHunterStairwellPoints(BKey, SwIdx, FloorIdx, Ent, Land, Inter, RL, RR);
		FVector Dest = bOutdoorsStreet ? (Ent + FVector(220.f, 180.f, -55.f)) : ((RoomIdx == 0) ? RL : RR);
		Dest.Z = bOutdoorsStreet ? FastGroundZ(Dest.X, Dest.Y) : (Dest.Z - 155.f);
		PlayerPawn->SetCameraMode(EP6CameraMode::SoldierAK47);
		PlayerPawn->ForcePoseAndTarget(Dest, (Land - Dest).Rotation());
	};

	auto HasVisibleIndoorHunter = [&]() -> bool
	{
		UWorld* W = GetWorldSafe();
		const FVector PlayerEye = PlayerPawn->GetActorLocation() + FVector(0.f, 0.f, 155.f);
		for (const FActiveFpvDrone& D : FpvSys.GetActiveDrones())
		{
			if (!D.bIsPlayerHunter || !D.bHunterIndoors) continue;
			if (FMath::Abs(PlayerEye.Z - D.Quad.PosCm.Z) > 195.f) continue;
			const float D2 = FVector::DistSquared(PlayerEye, D.Quad.PosCm);
			if (D2 < 260.f * 260.f || D2 > 1350.f * 1350.f) continue;
			FCollisionQueryParams QP(SCENE_QUERY_STAT(P6Shot1Vis), false);
			QP.AddIgnoredActors(WorldOnlyIgnoreActors);
			QP.AddIgnoredActor(PlayerPawn.Get());
			if (D.Actor.IsValid()) QP.AddIgnoredActor(D.Actor.Get());
			FHitResult Hit;
			if (!W || !W->LineTraceSingleByChannel(Hit, PlayerEye, D.Quad.PosCm, ECC_Visibility, QP))
			{
				return true;
			}
		}
		return false;
	};

	auto HasVisiblePreDetonationTerminalHunter = [&]() -> bool
	{
		UWorld* W = GetWorldSafe();
		const FVector PlayerEye = PlayerPawn->GetActorLocation() + FVector(0.f, 0.f, 155.f);
		for (const FActiveFpvDrone& D : FpvSys.GetActiveDrones())
		{
			if (!D.bIsPlayerHunter || D.bHunterIndoors || D.HunterPhase != EHunterFpvPhase::TerminalAttack) continue;
			const float D2 = FVector::DistSquared(PlayerEye, D.Quad.PosCm);
			if (D2 < 450.f * 450.f || D2 > 2200.f * 2200.f) continue;
			FCollisionQueryParams QP(SCENE_QUERY_STAT(P6Shot2Vis), false);
			QP.AddIgnoredActors(WorldOnlyIgnoreActors);
			QP.AddIgnoredActor(PlayerPawn.Get());
			if (D.Actor.IsValid()) QP.AddIgnoredActor(D.Actor.Get());
			FHitResult Hit;
			if (!W || !W->LineTraceSingleByChannel(Hit, PlayerEye, D.Quad.PosCm, ECC_Visibility, QP))
			{
				return true;
			}
		}
		return false;
	};

	auto LogRemainingHunters = [&](int32 WaveNum)
	{
		const FVector PLoc = PlayerPawn->GetActorLocation();
		for (const FActiveFpvDrone& D : FpvSys.GetActiveDrones())
		{
			if (!D.bIsPlayerHunter) continue;
			STimedOutLogs.Add(FString::Printf(
				TEXT("{\"wave\":%d,\"slot\":%d,\"bkey\":\"%s\",\"nav\":%d,\"in\":%s,\"fl\":%d,\"goal_fl\":%d,\"sw\":%d,\"dist_m\":%.1f,\"pos\":[%.0f,%.0f,%.0f],\"wp\":[%.0f,%.0f,%.0f]}"),
				WaveNum, D.HunterSlot, *D.HunterSearchBKey, D.HunterNavAct,
				D.bHunterIndoors ? TEXT("true") : TEXT("false"),
				D.HunterCurFloor, D.HunterGoalFloor, D.HunterStairwellIdx,
				FVector::Dist(D.Quad.PosCm, PLoc) * 0.01f,
				D.Quad.PosCm.X, D.Quad.PosCm.Y, D.Quad.PosCm.Z,
				D.HunterActiveWp.X, D.HunterActiveWp.Y, D.HunterActiveWp.Z));
		}
	};

	if (AutoVerifyStep >= 1 && AutoVerifyStep <= 3 && !SShot1Taken && ((FpvSys.GetTotalHunterStairTransitions() >= 1 && HasVisibleIndoorHunter()) || (AutoVerifyStep == 3 && SWaveElapsedT >= 22.f)))
	{
		SShot1Taken = true;
		AimPlayerAtNearestHunter(MothershipSys.GetWorldLoc());
		GrabTestShotD(TEXT("hunter_ppo_ue4_01_indoor_stairs.png"));
	}
	if (AutoVerifyStep == 4 && SShotFlushWaitT <= 0.f && !SShot2Taken && (HasVisiblePreDetonationTerminalHunter() || SWaveElapsedT >= 18.f))
	{
		SShot2Taken = true;
		AimPlayerAtNearestHunter(MothershipSys.GetWorldLoc());
		GrabTestShotD(TEXT("hunter_ppo_ue4_02_terminal_engage.png"));
	}

	if (AutoVerifyStep == 0 && AutoVerifyTimer <= 0.f)
	{
		STotalTestT = 0.f;
		SWaveElapsedT = 0.f;
		SAkBurstT = 0.f;
		SShotFlushWaitT = 0.f;
		SShot1Taken = false;
		SShot2Taken = false;
		SWave1MovedIn = true;
		SLeadInLaunched = false;
		SFpsBuf.Reset();
		STimedOutLogs.Reset();
		InfantrySys.SetHalfPersonnelPaused(true);
		MothershipSys.ForceMoveToStandoff(685.f);

		// 10s Standard Lead-In: D-30 SEAD + first 7 standard bot-hunting FPVs engage northern AA while GG waits indoors
		FpvSys.ClearWaveHuntersAndRefillForTest();
		SetWavePose(TEXT("res_70"), 0, 3, 0, false);
		MothershipSys.ForceAttackCycle(false);
		MothershipSys.LaunchStandardBotSalvoForTest(7);
		AutoVerifyStep = 1;
		SWaveElapsedT = 0.f;
	}
	else if (AutoVerifyStep == 1)
	{
		if (!SLeadInLaunched && SWaveElapsedT >= 10.0f)
		{
			SLeadInLaunched = true;
			FpvSys.ClearWaveHuntersAndRefillForTest();
			FpvSys.LaunchPlayerHunters({0, 1, 2}, PlayerPawn->GetActorLocation(), true);
			MothershipSys.LaunchStandardBotSalvoForTest(7);
		}
		AimPlayerAtNearestHunter(MothershipSys.GetWorldLoc());
		TryPlayerReturnFire();
		if (SLeadInLaunched && (SWaveElapsedT >= 90.f || (FpvSys.GetActivePlayerHunterCount() == 0 && SWaveElapsedT >= 13.0f)) && SShotFlushWaitT <= 0.f)
		{
			LogRemainingHunters(1);
			// Wave 2: GG deep inside res_93 highrise floor 4 room 2 (climb 1->2->3->4)
			MothershipSys.ForceMoveToStandoff(685.f);
			FpvSys.ClearWaveHuntersAndRefillForTest();
			SetWavePose(TEXT("res_93"), 0, 4, 1, false);
			const FVector W2Anchor = PlayerPawn->GetActorLocation() + FVector(180.f, -150.f, 0.f);
			FpvSys.LaunchPlayerHunters({0, 1, 2}, W2Anchor, false);
			MothershipSys.LaunchStandardBotSalvoForTest(7);
			AutoVerifyStep = 2;
			SWaveElapsedT = 0.f;
		}
	}
	else if (AutoVerifyStep == 2)
	{
		AimPlayerAtNearestHunter(MothershipSys.GetWorldLoc());
		TryPlayerReturnFire();
		if ((SWaveElapsedT >= 80.f || (FpvSys.GetActivePlayerHunterCount() == 0 && SWaveElapsedT >= 3.0f)) && SShotFlushWaitT <= 0.f)
		{
			LogRemainingHunters(2);
			// Wave 3: GG inside res_70 stairwell #2 floor 2 with Floor 4 hint -> climbs to 4, checks rooms, descends 4->3->2
			MothershipSys.ForceMoveToStandoff(685.f);
			FpvSys.ClearWaveHuntersAndRefillForTest();
			SetWavePose(TEXT("res_70"), 1, 2, 0, false);
			const FVector W3Anchor = PlayerPawn->GetActorLocation() + FVector(-140.f, 140.f, 610.f);
			FpvSys.LaunchPlayerHunters({0, 1, 2}, W3Anchor, false);
			MothershipSys.LaunchStandardBotSalvoForTest(7);
			AutoVerifyStep = 3;
			SWaveElapsedT = 0.f;
		}
	}
	else if (AutoVerifyStep == 3)
	{
		AimPlayerAtNearestHunter(MothershipSys.GetWorldLoc());
		TryPlayerReturnFire();
		if ((SWaveElapsedT >= 80.f || (FpvSys.GetActivePlayerHunterCount() == 0 && SWaveElapsedT >= 3.0f)) && SShotFlushWaitT <= 0.f)
		{
			LogRemainingHunters(3);
			// Wave 4: GG fights on univermag west avenue facing approaching hunters
			MothershipSys.ForceMoveToStandoff(685.f);
			FpvSys.ClearWaveHuntersAndRefillForTest();
			UncullAllComponentsForBuilding(TEXT("univermag"));
			const FP6BuildingDesc* UB = Scenario.Buildings.Find(TEXT("univermag"));
			const FVector W4Dest = UB
				? FVector(UB->BoxMin.X - 340.f, UB->CenterWorld.Y, FastGroundZ(UB->BoxMin.X - 340.f, UB->CenterWorld.Y))
				: PlayerPawn->GetActorLocation();
			PlayerPawn->SetCameraMode(EP6CameraMode::SoldierAK47);
			PlayerPawn->ForcePoseAndTarget(W4Dest, (MothershipSys.GetWorldLoc() - W4Dest).Rotation());
			const FVector W4Anchor = PlayerPawn->GetActorLocation();
			MothershipSys.ForceAttackCycle(false);
			FpvSys.LaunchPlayerHunters({0, 1, 2}, W4Anchor, true);
			MothershipSys.LaunchStandardBotSalvoForTest(7);
			AutoVerifyStep = 4;
			SWaveElapsedT = 0.f;
		}
	}
	else if (AutoVerifyStep == 4)
	{
		AimPlayerAtNearestHunter(MothershipSys.GetWorldLoc());
		TryPlayerReturnFire();
		if ((FpvSys.GetActivePlayerHunterCount() == 0 && SWaveElapsedT >= 3.0f) || SWaveElapsedT >= 70.f)
		{
			LogRemainingHunters(4);
			AutoVerifyStep = 5;
			AutoVerifyTimer = 0.8f;
		}
	}
	else if (AutoVerifyStep == 5 && AutoVerifyTimer <= 0.f)
	{
		const int32 Launched = FpvSys.GetTotalHuntersLaunched();
		const int32 Hits = FpvSys.GetTotalHunterHitsOnPlayer();
		const int32 ShotByP = FpvSys.GetTotalHunterShotByPlayer();
		const int32 LostAA = FpvSys.GetTotalHunterLostToBotAA();
		const int32 Engaged = Hits + ShotByP;
		const int32 Resolved = Engaged + LostAA;
		const int32 TimedOut = FMath::Max(0, Launched - Resolved);
		const float EngPct = (Resolved > 0) ? (100.f * static_cast<float>(Engaged) / static_cast<float>(Resolved)) : 0.f;
		const float EngOfLaunchedPct = (Launched > 0) ? (100.f * static_cast<float>(Engaged) / static_cast<float>(Launched)) : 0.f;
		double SumF = 0.0;
		for (float V : SFpsBuf) SumF += static_cast<double>(V);
		const float MeanFps = SFpsBuf.Num() > 0 ? static_cast<float>(SumF / static_cast<double>(SFpsBuf.Num())) : LiveFPS;

		const FString TimedOutJoined = FString::Join(STimedOutLogs, TEXT(", "));
		const FString JsonOut = FString::Printf(
			TEXT("{\n  \"policy_loaded\": %s,\n  \"paused_personnel\": %d,\n  \"total_fpv_launched\": %d,\n  \"standard_fpv_kills\": %d,\n  \"hunters_launched\": %d,\n  \"hunters_resolved\": %d,\n  \"hunters_timed_out\": %d,\n  \"hits_on_player\": %d,\n  \"shot_by_player\": %d,\n  \"lost_to_bot_aa\": %d,\n  \"player_engagement_pct\": %.2f,\n  \"engagement_of_launched_pct\": %.2f,\n  \"stair_transitions\": %d,\n  \"rooms_checked\": %d,\n  \"indoor_entries\": %d,\n  \"visual_locks\": %d,\n  \"avg_fps\": %.2f,\n  \"timed_out_details\": [%s],\n  \"shot_1\": \"D:/drone_ai_demos/hunter_ppo_ue4_01_indoor_stairs.png\",\n  \"shot_2\": \"D:/drone_ai_demos/hunter_ppo_ue4_02_terminal_engage.png\"\n}\n"),
			FpvSys.IsHunterPpoLoaded() ? TEXT("true") : TEXT("false"),
			InfantrySys.GetPausedPersonnelCount(),
			FpvSys.GetTotalLaunched(),
			FpvSys.GetTotalKills(),
			Launched,
			Resolved,
			TimedOut,
			Hits,
			ShotByP,
			LostAA,
			EngPct,
			EngOfLaunchedPct,
			FpvSys.GetTotalHunterStairTransitions(),
			FpvSys.GetTotalHunterRoomsChecked(),
			FpvSys.GetTotalHunterIndoorEntries(),
			FpvSys.GetTotalHunterVisualLocks(),
			MeanFps,
			*TimedOutJoined);
		FFileHelper::SaveStringToFile(JsonOut, TEXT("D:/drone_ai_demos/hunter_ppo_ue4_verify.json"), FFileHelper::EEncodingOptions::ForceUTF8WithoutBOM);
		WriteMatchReportJson(true);

		GbPripyatAudioShuttingDown = true;
		ScheduledSounds.Reset();
		FpvSys.StopAllDroneAudio();
		MothershipSys.StopDroneAudio();
		if (AmbienceComp && IsValid(AmbienceComp))
		{
			AmbienceComp->Stop();
			AmbienceComp = nullptr;
		}
		FGenericPlatformMisc::RequestExit(false);
		AutoVerifyStep = 6;
	}
}
