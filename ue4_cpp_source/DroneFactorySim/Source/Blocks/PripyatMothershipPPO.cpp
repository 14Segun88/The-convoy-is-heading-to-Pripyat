#include "PripyatMothershipPPO.h"
#include "PripyatP6CombatManager.h"
#include "PripyatFpvKamikaze.h"
#include "PripyatALifeDefense.h"

#include "Components/AudioComponent.h"
#include "Components/StaticMeshComponent.h"
#include "Dom/JsonObject.h"
#include "Engine/Engine.h"
#include "Engine/GameViewportClient.h"
#include "Engine/StaticMesh.h"
#include "Engine/StaticMeshActor.h"
#include "Engine/World.h"
#include "GameFramework/PlayerController.h"
#include "Misc/FileHelper.h"
#include "Serialization/JsonReader.h"
#include "Serialization/JsonSerializer.h"
#include "Sound/SoundAttenuation.h"
#include "Sound/SoundBase.h"
#include <cmath>

namespace
{
	static const FVector MothershipHardpointsCm[12] = {
		FVector(34.f, -212.f, -30.f),
		FVector(34.f,  212.f, -30.f),
		FVector(34.f, -152.f, -30.f),
		FVector(34.f,  152.f, -30.f),
		FVector(34.f,  -92.f, -30.f),
		FVector(34.f,   92.f, -30.f),
		FVector(-38.f, -212.f, -30.f),
		FVector(-38.f,  212.f, -30.f),
		FVector(-38.f, -152.f, -30.f),
		FVector(-38.f,  152.f, -30.f),
		FVector(-38.f,  -92.f, -30.f),
		FVector(-38.f,   92.f, -30.f),
	};
}

bool FMothershipPPOPolicy::ParseDenseLayer(const TSharedPtr<FJsonObject>& Obj, FPpoDenseLayer& OutLayer, bool bDefaultTanh)
{
	if (!Obj.IsValid()) return false;
	const TArray<TSharedPtr<FJsonValue>>* WRows = nullptr;
	const TArray<TSharedPtr<FJsonValue>>* BArr = nullptr;
	if (!Obj->TryGetArrayField(TEXT("w"), WRows) || !WRows || !Obj->TryGetArrayField(TEXT("b"), BArr) || !BArr)
	{
		return false;
	}
	OutLayer.OutDim = WRows->Num();
	if (OutLayer.OutDim <= 0 || BArr->Num() != OutLayer.OutDim) return false;
	const TArray<TSharedPtr<FJsonValue>>* Row0 = nullptr;
	if (!(*WRows)[0]->TryGetArray(Row0) || !Row0 || Row0->Num() <= 0) return false;
	OutLayer.InDim = Row0->Num();
	OutLayer.Weights.SetNumZeroed(OutLayer.OutDim * OutLayer.InDim);
	OutLayer.Biases.SetNumZeroed(OutLayer.OutDim);

	for (int32 r = 0; r < OutLayer.OutDim; ++r)
	{
		OutLayer.Biases[r] = static_cast<float>((*BArr)[r]->AsNumber());
		const TArray<TSharedPtr<FJsonValue>>* RPtr = nullptr;
		if (!(*WRows)[r]->TryGetArray(RPtr) || !RPtr || RPtr->Num() != OutLayer.InDim) return false;
		for (int32 c = 0; c < OutLayer.InDim; ++c)
		{
			OutLayer.Weights[r * OutLayer.InDim + c] = static_cast<float>((*RPtr)[c]->AsNumber());
		}
	}
	FString ActStr;
	if (Obj->TryGetStringField(TEXT("act"), ActStr))
	{
		OutLayer.bTanh = (ActStr == TEXT("tanh"));
	}
	else
	{
		OutLayer.bTanh = bDefaultTanh;
	}
	return true;
}

bool FMothershipPPOPolicy::LoadFromDisk(FString& OutResolvedPath)
{
	bLoaded = false;
	OutResolvedPath = FP6NativeConfig::ResolveExternalOrBundledPath(TEXT("mothership_ppo_policy.json"));
	if (OutResolvedPath.IsEmpty()) return false;

	FString RawJson;
	if (!FFileHelper::LoadFileToString(RawJson, *OutResolvedPath)) return false;

	TSharedPtr<FJsonObject> Root;
	TSharedRef<TJsonReader<>> Reader = TJsonReaderFactory<>::Create(RawJson);
	if (!FJsonSerializer::Deserialize(Reader, Root) || !Root.IsValid()) return false;

	FString Fmt;
	if (!Root->TryGetStringField(TEXT("format"), Fmt) || Fmt != TEXT("MothershipPPO_v1")) return false;
	double OD = 20.0;
	if (Root->TryGetNumberField(TEXT("obs_dim"), OD)) ObsDim = static_cast<int32>(OD);

	Layers.Reset();
	const TArray<TSharedPtr<FJsonValue>>* LyrArr = nullptr;
	if (!Root->TryGetArrayField(TEXT("layers"), LyrArr) || !LyrArr || LyrArr->Num() == 0) return false;
	for (const auto& V : *LyrArr)
	{
		const TSharedPtr<FJsonObject>* LObj = nullptr;
		if (!V.IsValid() || !V->TryGetObject(LObj) || !LObj) return false;
		FPpoDenseLayer L;
		if (!ParseDenseLayer(*LObj, L, true)) return false;
		Layers.Add(MoveTemp(L));
	}

	const TSharedPtr<FJsonObject>* MObj = nullptr;
	const TSharedPtr<FJsonObject>* SObj = nullptr;
	const TSharedPtr<FJsonObject>* VObj = nullptr;
	if (!Root->TryGetObjectField(TEXT("head_move"), MObj) || !ParseDenseLayer(*MObj, HeadMove, false)) return false;
	if (!Root->TryGetObjectField(TEXT("head_strike"), SObj) || !ParseDenseLayer(*SObj, HeadStrike, false)) return false;
	if (!Root->TryGetObjectField(TEXT("head_value"), VObj) || !ParseDenseLayer(*VObj, HeadValue, false)) return false;

	MoveNamesRu.Reset();
	StrikeNamesRu.Reset();
	const TArray<TSharedPtr<FJsonValue>>* Arr = nullptr;
	if (Root->TryGetArrayField(TEXT("move_names_ru"), Arr) && Arr)
	{
		for (const auto& X : *Arr) MoveNamesRu.Add(X->AsString());
	}
	if (MoveNamesRu.Num() < 5)
	{
		MoveNamesRu = {TEXT("УХОД +100м (СКРЫТ.)"), TEXT("СТАНДОФФ 705м"), TEXT("ДОЗОР 640м"), TEXT("ОРБИТА ЧС"), TEXT("ОРБИТА ПЧС")};
	}
	if (Root->TryGetArrayField(TEXT("strike_names_ru"), Arr) && Arr)
	{
		for (const auto& X : *Arr) StrikeNamesRu.Add(X->AsString());
	}
	if (StrikeNamesRu.Num() < 6)
	{
		StrikeNamesRu = {TEXT("ДОРАЗВЕДКА"), TEXT("Д-30 ПВО (SEAD)"), TEXT("Д-30 ПЕХОТА"), TEXT("РОЙ FPV -> ПВО"), TEXT("РОЙ FPV -> ЗАЧИСТКА"), TEXT("УДАР Д-30 + РОЙ FPV")};
	}

	bLoaded = (Layers.Num() > 0 && HeadMove.OutDim == 5 && HeadStrike.OutDim == 6 && HeadValue.OutDim == 1);
	return bLoaded;
}

void FMothershipPPOPolicy::ForwardDense(const FPpoDenseLayer& L, const TArray<float>& In, TArray<float>& Out)
{
	Out.SetNumUninitialized(L.OutDim);
	const int32 N = FMath::Min(L.InDim, In.Num());
	const float* InPtr = In.GetData();
	for (int32 r = 0; r < L.OutDim; ++r)
	{
		const float* WRow = L.Weights.GetData() + r * L.InDim;
		float Sum = L.Biases[r];
		for (int32 c = 0; c < N; ++c)
		{
			Sum += InPtr[c] * WRow[c];
		}
		Out[r] = L.bTanh ? std::tanh(Sum) : Sum;
	}
}

int32 FMothershipPPOPolicy::SampleOrArgmax(const TArray<float>& Logits, float Temp)
{
	if (Logits.Num() == 0) return 0;
	if (Temp <= 0.05f)
	{
		int32 BestI = 0;
		float BestV = Logits[0];
		for (int32 i = 1; i < Logits.Num(); ++i)
		{
			if (Logits[i] > BestV)
			{
				BestV = Logits[i];
				BestI = i;
			}
		}
		return BestI;
	}
	float Mx = Logits[0];
	for (int32 i = 1; i < Logits.Num(); ++i) Mx = FMath::Max(Mx, Logits[i]);
	const float InvT = 1.f / Temp;
	TArray<float> Exps;
	Exps.SetNumUninitialized(Logits.Num());
	float Tot = 0.f;
	for (int32 i = 0; i < Logits.Num(); ++i)
	{
		const float E = FMath::Exp(FMath::Clamp((Logits[i] - Mx) * InvT, -25.f, 0.f));
		Exps[i] = E;
		Tot += E;
	}
	if (Tot <= 1e-6f) return 0;
	const float R = FMath::FRand() * Tot;
	float Acc = 0.f;
	for (int32 i = 0; i < Exps.Num(); ++i)
	{
		Acc += Exps[i];
		if (R <= Acc) return i;
	}
	return Exps.Num() - 1;
}

void FMothershipPPOPolicy::Infer(const TArray<float>& Obs, float Temp, int32& OutMoveIdx, int32& OutStrikeIdx, float& OutValue) const
{
	if (!bLoaded)
	{
		OutMoveIdx = 1;
		OutStrikeIdx = 5;
		OutValue = 0.f;
		return;
	}
	TArray<float> A = Obs;
	TArray<float> B;
	for (const FPpoDenseLayer& L : Layers)
	{
		ForwardDense(L, A, B);
		A = MoveTemp(B);
	}
	TArray<float> Lm, Ls, Val;
	ForwardDense(HeadMove, A, Lm);
	ForwardDense(HeadStrike, A, Ls);
	ForwardDense(HeadValue, A, Val);
	OutMoveIdx = SampleOrArgmax(Lm, Temp);
	OutStrikeIdx = SampleOrArgmax(Ls, Temp);
	OutValue = Val.Num() > 0 ? Val[0] : 0.f;
}

FVector FP6MothershipSystem::GetP6BaseCenterOffset(const APripyatP6CombatManager* InMgr)
{
	const FVector Off = InMgr ? InMgr->GetCityOffset() : FVector::ZeroVector;
	return FVector(-8960.f + Off.X, 25887.f + Off.Y, Off.Z);
}

void FP6MothershipSystem::Init(APripyatP6CombatManager* InMgr)
{
	Mgr = InMgr;
	FString PpoPath;
	Policy.LoadFromDisk(PpoPath);

	UWorld* W = Mgr ? Mgr->GetWorldSafe() : nullptr;
	if (!W) return;

	UStaticMesh* CarrierSM = LoadObject<UStaticMesh>(nullptr, TEXT("/Game/Pripyat2009/DefenseKit/SM_Def_Mothership_Carrier.SM_Def_Mothership_Carrier"));
	UStaticMesh* FpvSM = LoadObject<UStaticMesh>(nullptr, TEXT("/Game/Pripyat2009/DefenseKit/SM_Def_FPV_Kamikaze.SM_Def_FPV_Kamikaze"));
	UStaticMesh* SphereSM = LoadObject<UStaticMesh>(nullptr, TEXT("/Engine/BasicShapes/Sphere.Sphere"));
	UStaticMesh* BeaconSM = LoadObject<UStaticMesh>(nullptr, TEXT("/Game/Pripyat2009/DefenseKit/SM_Def_Tracer.SM_Def_Tracer"));
	UMaterialInterface* GlowRedMat = LoadObject<UMaterialInterface>(nullptr, TEXT("/Game/Pripyat2009/DefenseKit/M_Def_Glow_Red.M_Def_Glow_Red"));
	Mgr->KeepAssetAlive(CarrierSM);
	Mgr->KeepAssetAlive(FpvSM);
	Mgr->KeepAssetAlive(SphereSM);
	Mgr->KeepAssetAlive(BeaconSM);
	Mgr->KeepAssetAlive(GlowRedMat);

	FActorSpawnParameters Sp;
	Sp.SpawnCollisionHandlingOverride = ESpawnActorCollisionHandlingMethod::AlwaysSpawn;

	Carrier3DAttenuation = NewObject<USoundAttenuation>(Mgr, TEXT("MothershipCarrier3DAttenuation"));
	if (Carrier3DAttenuation)
	{
		FSoundAttenuationSettings& Att = Carrier3DAttenuation->Attenuation;
		Att.bAttenuate = true;
		Att.bSpatialize = true;
		Att.AttenuationShape = EAttenuationShape::Sphere;
		Att.AttenuationShapeExtents = FVector(2800.f, 0.f, 0.f);
		Att.FalloffDistance = 86000.f;
		Att.bAttenuateWithLPF = true;
		Att.LPFRadiusMin = 3200.f;
		Att.LPFRadiusMax = 84000.f;
		Att.LPFFrequencyAtMin = 16000.f;
		Att.LPFFrequencyAtMax = 1400.f;
		Mgr->KeepAssetAlive(Carrier3DAttenuation);
	}
	USoundBase* CarrierLoopSnd = Mgr->FindSound(TEXT("mothership_heavy_loop"));

	const FVector Park(0.f, 0.f, -15500.f);
	if (CarrierSM)
	{
		if (AStaticMeshActor* CA = W->SpawnActor<AStaticMeshActor>(Park, FRotator::ZeroRotator, Sp))
		{
			CA->SetMobility(EComponentMobility::Movable);
			if (UStaticMeshComponent* SMC = CA->GetStaticMeshComponent())
			{
				SMC->SetMobility(EComponentMobility::Movable);
				SMC->SetStaticMesh(CarrierSM);
				SMC->SetWorldScale3D(FVector(1.65f, 1.65f, 1.65f));
				SMC->SetCastShadow(false);
				SMC->SetCullDistance(280000.f);
				SMC->SetCollisionEnabled(ECollisionEnabled::QueryOnly);
				SMC->SetCollisionResponseToAllChannels(ECR_Ignore);
				SMC->SetCollisionResponseToChannel(ECC_Visibility, ECR_Block);
				UStaticMesh* UseBeaconSM = SphereSM ? SphereSM : BeaconSM;
				if (UseBeaconSM)
				{
					if (UStaticMeshComponent* BC = NewObject<UStaticMeshComponent>(CA, TEXT("MothershipStrobeBeacon")))
					{
						BC->RegisterComponent();
						BC->AttachToComponent(SMC, FAttachmentTransformRules::KeepRelativeTransform);
						BC->SetMobility(EComponentMobility::Movable);
						BC->SetStaticMesh(UseBeaconSM);
						if (GlowRedMat) BC->SetMaterial(0, GlowRedMat);
						BC->SetRelativeLocation(FVector(0.f, 0.f, -55.f));
						BC->SetRelativeScale3D(SphereSM ? FVector(1.65f, 1.65f, 1.65f) : FVector(1.0f, 2.5f, 2.5f));
						BC->SetCastShadow(false);
						BC->SetCollisionEnabled(ECollisionEnabled::NoCollision);
					}
				}
				if (UAudioComponent* AC = NewObject<UAudioComponent>(CA, TEXT("MothershipHeavyAudio")))
				{
					AC->AttachToComponent(SMC, FAttachmentTransformRules::KeepRelativeTransform);
					AC->bAutoActivate = false;
					AC->bAutoDestroy = false;
					AC->bAllowSpatialization = true;
					AC->AttenuationSettings = Carrier3DAttenuation;
					AC->Priority = 1.4f;
					if (CarrierLoopSnd) AC->SetSound(CarrierLoopSnd);
					AC->RegisterComponent();
					CarrierAudioComp = AC;
				}
			}
			CarrierActor = CA;
			Mgr->AddIgnoreActorForPlayerAndWorld(CA);
		}
	}

	DockedFpvActors.Reset();
	if (FpvSM)
	{
		for (int32 i = 0; i < 12; ++i)
		{
			if (AStaticMeshActor* FA = W->SpawnActor<AStaticMeshActor>(Park, FRotator::ZeroRotator, Sp))
			{
				FA->SetMobility(EComponentMobility::Movable);
				if (UStaticMeshComponent* SMC = FA->GetStaticMeshComponent())
				{
					SMC->SetMobility(EComponentMobility::Movable);
					SMC->SetStaticMesh(FpvSM);
					SMC->SetWorldScale3D(FVector(0.85f, 0.85f, 0.85f));
					SMC->SetCastShadow(false);
					SMC->SetCullDistance(220000.f);
					SMC->SetCollisionEnabled(ECollisionEnabled::NoCollision);
				}
				DockedFpvActors.Add(FA);
				Mgr->AddIgnoreActorForPlayerAndWorld(FA);
			}
		}
	}

	Reset();
}

void FP6MothershipSystem::ComputeSpawnPose(FVector& OutLoc, float& OutYawDeg, float DistM) const
{
	const FVector C = GetP6BaseCenterOffset(Mgr);
	const float AngRad = FMath::DegreesToRadians(-112.f); // North-Northwest of P6 (opposite District 1)
	const float DistCm = DistM * 100.f;
	const float Wx = C.X + FMath::Cos(AngRad) * DistCm;
	const float Wy = C.Y + FMath::Sin(AngRad) * DistCm;
	const float Gz = Mgr ? Mgr->FastGroundZ(Wx, Wy) : C.Z;
	const float AglCm = (Mgr ? Mgr->GetConfig().MothershipTargetAglM : 142.f) * 100.f;
	OutLoc = FVector(Wx, Wy, Gz + AglCm);
	OutYawDeg = FMath::RadiansToDegrees(FMath::Atan2(C.Y - Wy, C.X - Wx));
}

void FP6MothershipSystem::StopDroneAudio()
{
	if (UAudioComponent* AC = CarrierAudioComp.Get())
	{
		if (AC->IsPlaying()) AC->Stop();
	}
}

bool FP6MothershipSystem::IsDroneAudioPlaying() const
{
	const UAudioComponent* AC = CarrierAudioComp.Get();
	return AC && AC->IsPlaying();
}

void FP6MothershipSystem::Reset()
{
	StopDroneAudio();
	const FP6NativeConfig& Cfg = Mgr->GetConfig();
	bBotControlled = Cfg.bBotEnabledOnStart;
	bDeployed = true;
	bThermalFLIR = false;
	bP6DistrictLocked = false;
	bVisLocked = false;
	bReconCamActive = false;

	MaxHP = Cfg.MothershipMaxHP;
	HP = MaxHP;
	UnderFireTimer = 0.f;
	DownedRespawnTimer = 0.f;

	BotTime = 0.f;
	OrbitAngRad = FMath::DegreesToRadians(-112.f);
	OrbitRadiusCm = Cfg.MothershipStandoffRadiusM * 100.f;
	OrbitDir = 1.f;
	TargetAglM = Cfg.MothershipTargetAglM;
	PpoTimer = 0.85f;
	SensorTimer = 0.f;
	NextArtyTime = 2.0f;
	NextFpvTime = 3.5f;
	NextReconDipTime = 14.f;
	ReconDipLeft = 0.f;
	PpoMoveIdx = 1;
	PpoStrikeIdx = 5;
	PpoValue = 0.f;
	PpoMoveRu = TEXT("СТАНДОФФ 705м");
	PpoStrikeRu = TEXT("УДАР Д-30 + РОЙ FPV");
	BotStateRu = bBotControlled ? TEXT("PPO: СТАНДОФФ") : TEXT("РУЧНОЕ УПРАВЛЕНИЕ [2]");

	TimesShotDown = 0;
	ArtyStrikesCalled = 0;
	FpvSalvosLaunched = 0;
	RetreatStealthS = 0.f;
	AlertTimerLeft = 0.f;
	BotFrameIdx = 0;
	SensorCursor = 0;
	LockedTargets.Reset();
	OpticalBoxes.Reset();
	CurZoom = 1.0f;
	TargetZoom = 1.0f;

	PlayerSpottedCount = 0;
	PlayerVisibleTotalS = 0.f;
	bPlayerInSightNow = false;
	bPlayerSightingEpisodeOpen = false;
	PlayerLostSightTimer = 99.f;
	PlayerSightingProbeTimer = 0.f;
	LastKnownPlayerLoc = FVector::ZeroVector;
	PrevTrackedPlayerLoc = FVector::ZeroVector;
	LastKnownPlayerVel = FVector::ZeroVector;
	bHasLastKnownPlayerLoc = false;
	LastPlayerSeenBotTime = -100.f;
	NextHunterDispatchTime = Cfg.PlayerHunterFirstDispatchS;
	HunterSearchSectorCursor = 0;
	PlayerSightingHistory.Reset();

	ComputeSpawnPose(Loc, BodyYawDeg, Cfg.MothershipSpawnDistM);
	AimGimbalAtP6Center();
	VelCmS = FVector::ZeroVector;
	CachedAnchorXY = FVector2D(GetP6BaseCenterOffset(Mgr).X, GetP6BaseCenterOffset(Mgr).Y);
	SyncCarrierAndRackTransforms();
}

void FP6MothershipSystem::SyncCarrierAndRackTransforms()
{
	const bool bShow = bDeployed && (DownedRespawnTimer <= 0.f) && !bReconCamActive;
	const FRotator BodyRot(0.f, BodyYawDeg, 0.f);
	if (CarrierActor.IsValid())
	{
		APripyatP6CombatManager::SetPoolActorVisible(CarrierActor.Get(), bShow);
		CarrierActor->SetActorLocationAndRotation(Loc, BodyRot);
	}
	if (UAudioComponent* AC = CarrierAudioComp.Get())
	{
		const bool bAliveFlight = bDeployed && (DownedRespawnTimer <= 0.f) && !IsEngineExitRequested();
		if (!bAliveFlight)
		{
			if (AC->IsPlaying()) AC->Stop();
		}
		else if (Mgr)
		{
			const FVector CamLoc = Mgr->GetActiveCameraLoc();
			const FVector ToCam = CamLoc - Loc;
			const float DistCm = ToCam.Size();
			if (DistCm > 88000.f)
			{
				if (AC->IsPlaying()) AC->Stop();
			}
			else
			{
				if (!AC->IsPlaying()) AC->Play(FMath::FRandRange(0.f, 2.5f));
				const FVector ToCamDir = (DistCm > 1.f) ? (ToCam / DistCm) : FVector(1.f, 0.f, 0.f);
				const float VRadMps = FVector::DotProduct(VelCmS * 0.01f, ToCamDir);
				const float Doppler = FMath::Clamp(343.f / FMath::Max(200.f, 343.f - VRadMps), 0.88f, 1.18f);
				const float LoadPitch = 0.92f + 0.16f * FMath::Clamp(VelCmS.Size() / 1600.f, 0.f, 1.2f);
				AC->SetPitchMultiplier(FMath::Clamp(LoadPitch * Doppler, 0.80f, 1.38f));
				AC->SetVolumeMultiplier(bReconCamActive ? 0.48f : 0.95f);
			}
		}
	}
	FP6FpvSwarmSystem* FpvSys = Mgr ? Mgr->GetFpvSys() : nullptr;
	for (int32 i = 0; i < DockedFpvActors.Num(); ++i)
	{
		AStaticMeshActor* FA = DockedFpvActors[i].Get();
		if (!FA) continue;
		const bool bSlotLoaded = bShow && (!FpvSys || FpvSys->IsSlotLoaded(i));
		APripyatP6CombatManager::SetPoolActorVisible(FA, bSlotLoaded);
		if (bSlotLoaded)
		{
			FA->SetActorLocationAndRotation(GetHardpointWorldLoc(i), BodyRot);
		}
	}
}

void FP6MothershipSystem::SetHardpointVisible(int32 SlotIdx, bool bVisible)
{
	if (!DockedFpvActors.IsValidIndex(SlotIdx)) return;
	if (AStaticMeshActor* FA = DockedFpvActors[SlotIdx].Get())
	{
		APripyatP6CombatManager::SetPoolActorVisible(FA, bVisible && !bReconCamActive);
		if (bVisible && !bReconCamActive)
		{
			FA->SetActorLocationAndRotation(GetHardpointWorldLoc(SlotIdx), GetBodyRot());
		}
	}
}

FVector FP6MothershipSystem::GetHardpointWorldLoc(int32 SlotIdx) const
{
	const int32 Idx = FMath::Clamp(SlotIdx, 0, 11);
	const FVector Off = MothershipHardpointsCm[Idx] * 1.65f;
	const float Rad = FMath::DegreesToRadians(BodyYawDeg);
	const float Cs = FMath::Cos(Rad), Sn = FMath::Sin(Rad);
	return FVector(Loc.X + Off.X * Cs - Off.Y * Sn, Loc.Y + Off.X * Sn + Off.Y * Cs, Loc.Z + Off.Z);
}

FVector FP6MothershipSystem::GetForwardVector2D() const
{
	const float Rad = FMath::DegreesToRadians(BodyYawDeg);
	return FVector(FMath::Cos(Rad), FMath::Sin(Rad), 0.f);
}

float FP6MothershipSystem::GetCurFOV() const
{
	return FMath::Clamp(86.f / FMath::Max(1.f, CurZoom), 8.6f, 88.f);
}

void FP6MothershipSystem::AdjustZoom(int32 StepDir)
{
	if (StepDir == 0) return;
	const float Prev = TargetZoom;
	TargetZoom = FMath::Clamp(TargetZoom * (StepDir > 0 ? 1.28f : 0.78f), 1.0f, 10.0f);
	if (TargetZoom > Prev + 0.05f) Mgr->PlaySound2DImmediate(TEXT("recon_zoom_in"), 0.55f);
	else if (TargetZoom < Prev - 0.05f) Mgr->PlaySound2DImmediate(TEXT("recon_zoom_out"), 0.55f);
}

void FP6MothershipSystem::ToggleThermalFLIR()
{
	bThermalFLIR = !bThermalFLIR;
	if (Mgr)
	{
		Mgr->PlaySound2DImmediate(bThermalFLIR ? TEXT("recon_thermal_on") : TEXT("recon_thermal_off"), 0.65f);
		Mgr->UpdateSkeletalWarmHighlight(bThermalFLIR, true);
	}
}

void FP6MothershipSystem::ToggleBotMode()
{
	bBotControlled = !bBotControlled;
	BotStateRu = bBotControlled ? TEXT("PPO: БОТ АКТИВЕН") : TEXT("БПЛА-МАТКА: РУЧНОЙ РЕЖИМ");
	if (Mgr)
	{
		Mgr->SetStatusBanner(bBotControlled ? TEXT("ИИ БПЛА-МАТКИ PPO ВКЛЮЧЕН") : TEXT("ИИ БПЛА-МАТКИ PPO ОТКЛЮЧЕН (РУЧНОЕ УПРАВЛЕНИЕ)"), 2.4f);
	}
}

void FP6MothershipSystem::ApplyPlayerFlightInput(float Dt, float FwdIn, float RightIn, float UpIn, bool bTurbo, float YawDeltaDeg, float PitchDeltaDeg)
{
	if (!IsDeployed()) return;
	GimbalYawDeg = FMath::UnwindDegrees(GimbalYawDeg + YawDeltaDeg);
	GimbalPitchDeg = FMath::Clamp(GimbalPitchDeg + PitchDeltaDeg, -86.f, 12.f);
	BodyYawDeg = FRotator::NormalizeAxis(BodyYawDeg + FMath::FindDeltaAngleDegrees(BodyYawDeg, GimbalYawDeg) * FMath::Min(1.f, Dt * 4.5f));

	const float Spd = bTurbo ? 3400.f : 2150.f;
	const float Yr = FMath::DegreesToRadians(GimbalYawDeg);
	const FVector Fwd2D(FMath::Cos(Yr), FMath::Sin(Yr), 0.f);
	const FVector Right2D(-Fwd2D.Y, Fwd2D.X, 0.f);

	FVector Move = (Fwd2D * FwdIn + Right2D * RightIn);
	if (!Move.IsNearlyZero()) Move = Move.GetSafeNormal() * Spd;
	Move.Z = UpIn * 1450.f;

	Loc += Move * Dt;
	const float Gz = Mgr ? Mgr->FastGroundZ(Loc.X, Loc.Y) : 0.f;
	Loc.Z = FMath::Clamp(Loc.Z, Gz + 2500.f, Gz + 36000.f);
	VelCmS = Move;
}

void FP6MothershipSystem::Tick(float Dt, EP6CameraMode CamMode, bool bPlayerControlledView)
{
	bReconCamActive = (CamMode == EP6CameraMode::ReconMothership);
	CurZoom = FMath::FInterpTo(CurZoom, TargetZoom, Dt, 10.f);
	if (AlertTimerLeft > 0.f) AlertTimerLeft = FMath::Max(0.f, AlertTimerLeft - Dt);
	if (UnderFireTimer > 0.f) UnderFireTimer = FMath::Max(0.f, UnderFireTimer - Dt);

	if (DownedRespawnTimer > 0.f)
	{
		DownedRespawnTimer = FMath::Max(0.f, DownedRespawnTimer - Dt);
		BotStateRu = FString::Printf(TEXT("ВОССТАНОВЛЕНИЕ %.0fс"), FMath::CeilToFloat(DownedRespawnTimer));
		if (DownedRespawnTimer <= 0.f)
		{
			bDeployed = true;
			HP = MaxHP;
			ComputeSpawnPose(Loc, BodyYawDeg, Mgr->GetConfig().MothershipSpawnDistM);
			GimbalYawDeg = BodyYawDeg;
			NextArtyTime = BotTime + 5.0f;
			NextFpvTime = BotTime + 8.5f;
			BotStateRu = bBotControlled ? TEXT("PPO: СТАНДОФФ") : TEXT("РУЧНОЕ УПРАВЛЕНИЕ");
		}
		SyncCarrierAndRackTransforms();
		return;
	}

	if (!bDeployed)
	{
		SyncCarrierAndRackTransforms();
		return;
	}

	BotTime += Dt;
	++BotFrameIdx;

	// Compute nearest active P6 defender distance + visual lock state
	float BestDistCm = 1e9f;
	const FP6ScenarioData& Scen = Mgr->GetScenario();
	for (const FP6GarrisonUnit& U : Scen.Units)
	{
		if (!U.bAlive || U.Cls == TEXT("stugna_p")) continue;
		const float D = FVector::Dist(Loc, U.SpawnLoc);
		if (D < BestDistCm) BestDistCm = D;
	}
	LastMinBotDistM = (BestDistCm < 1e8f) ? (BestDistCm * 0.01f) : 780.f;
	const FP6AirDefenseSystem* AdSys = Mgr->GetAirDefenseSys();
	bVisLocked = (AdSys && AdSys->HasActiveVisualLockOnMothership());

	if (LastMinBotDistM >= Mgr->GetConfig().VisualLossRangeM)
	{
		RetreatStealthS += Dt;
	}
	if (FP6FpvSwarmSystem* FpvSys = Mgr->GetFpvSys())
	{
		FpvSys->SetReloadSpeedMul((LastMinBotDistM >= Mgr->GetConfig().VisualLossRangeM) ? Mgr->GetConfig().FpvStealthReloadMul : 1.0f);
	}

	// Expire old targets cleanly
	for (int32 i = LockedTargets.Num() - 1; i >= 0; --i)
	{
		const FP6LockedTarget& T = LockedTargets[i];
		bool bKeep = (BotTime - T.SeenTime) <= 10.f;
		if (bKeep && !T.bIsPlayer)
		{
			const int32 UIdx = T.UnitId;
			if (!Scen.Units.IsValidIndex(UIdx) || !Scen.Units[UIdx].bAlive) bKeep = false;
		}
		if (!bKeep) LockedTargets.RemoveAt(i);
	}

	UpdatePlayerSightingState(Dt);

	const bool bTestHunterPpo80 = (Mgr && Mgr->IsHunterPpo80TestMode());
	if (bBotControlled && !bPlayerControlledView)
	{
		PpoTimer += Dt;
		if (PpoTimer >= 1.0f)
		{
			PpoTimer = 0.f;
			TArray<float> Obs;
			BuildPpoObs(Obs, LastMinBotDistM);
			int32 Am = 1, As = 5;
			float Val = 0.f;
			Policy.Infer(Obs, Mgr->GetConfig().PpoSampleTemp, Am, As, Val);
			PpoMoveIdx = Am;
			PpoStrikeIdx = As;
			PpoValue = Val;
			if (Policy.GetMoveNamesRu().IsValidIndex(Am)) PpoMoveRu = Policy.GetMoveNamesRu()[Am];
			if (Policy.GetStrikeNamesRu().IsValidIndex(As)) PpoStrikeRu = Policy.GetStrikeNamesRu()[As];
		}

		if (!bTestHunterPpo80)
		{
			StepBotOrbit(Dt);
		}

		SensorTimer += Dt;
		const float ScanIv = (LockedTargets.Num() >= 8) ? 0.32f : 0.20f;
		if (SensorTimer >= ScanIv)
		{
			SensorTimer = 0.f;
			ScanBotSensor((LockedTargets.Num() >= 8) ? 2 : 4);
		}

		if (!bTestHunterPpo80)
		{
			TryDispatchPlayerHunters();
		}

		if (LockedTargets.Num() > 0)
		{
			if ((PpoStrikeIdx == 1 || PpoStrikeIdx == 2 || PpoStrikeIdx == 5) && BotTime >= NextArtyTime)
			{
				TryCallBotArtillery(PpoStrikeIdx == 1 || PpoStrikeIdx == 5);
			}
			else if (BotTime >= NextArtyTime + 3.0f)
			{
				TryCallBotArtillery(true);
			}

			FP6FpvSwarmSystem* FpvSys = Mgr->GetFpvSys();
			const int32 Quota = Mgr->GetConfig().PlayerHunterFpvCount;
			const int32 ActiveHunters = FpvSys ? FpvSys->GetActivePlayerHunterCount() : 0;
			const int32 ReserveForHunters = FMath::Max(0, Quota - ActiveHunters);
			const int32 MinBatch = (LockedTargets.Num() <= 6) ? 3 : 5;
			if (FpvSys && (FpvSys->GetAmmo() - ReserveForHunters) >= MinBatch && FpvSys->GetActiveDroneCount() <= FMath::Max(2, 6 - ReserveForHunters))
			{
				if ((PpoStrikeIdx == 3 || PpoStrikeIdx == 4 || PpoStrikeIdx == 5) && BotTime >= NextFpvTime)
				{
					TryLaunchBotFpv(PpoStrikeIdx == 3, 6, MinBatch);
				}
				else if ((FpvSys->GetAmmo() - ReserveForHunters) >= 6 && BotTime >= NextFpvTime + 3.0f)
				{
					TryLaunchBotFpv(false, 6, MinBatch);
				}
			}
		}
	}
	else if (bBotControlled && bPlayerControlledView)
	{
		SensorTimer += Dt;
		if (SensorTimer >= 0.25f)
		{
			SensorTimer = 0.f;
			ScanBotSensor(2);
		}
		if (!bTestHunterPpo80)
		{
			TryDispatchPlayerHunters();
		}
	}

	if (CamMode == EP6CameraMode::ReconMothership)
	{
		UpdateOpticalDetections(1600, 900);
	}
	SyncCarrierAndRackTransforms();
}

void FP6MothershipSystem::TickPausedReconView(float Dt, EP6CameraMode CamMode)
{
	bReconCamActive = (CamMode == EP6CameraMode::ReconMothership);
	CurZoom = FMath::FInterpTo(CurZoom, TargetZoom, Dt, 10.f);
	if (CamMode == EP6CameraMode::ReconMothership)
	{
		UpdateOpticalDetections(1600, 900);
	}
	SyncCarrierAndRackTransforms();
}

void FP6MothershipSystem::BuildPpoObs(TArray<float>& OutObs, float MinDistM) const
{
	OutObs.SetNumZeroed(20);
	const FP6ScenarioData& Scen = Mgr->GetScenario();
	const FVector Ctr = GetP6BaseCenterOffset(Mgr);

	float DensQ[4] = {0.f, 0.f, 0.f, 0.f};
	float AAQ[4] = {0.f, 0.f, 0.f, 0.f};
	int32 TotActive = 0, DeadActive = 0;

	for (const FP6GarrisonUnit& U : Scen.Units)
	{
		if (U.Cls == TEXT("stugna_p")) continue;
		++TotActive;
		if (!U.bAlive)
		{
			++DeadActive;
			continue;
		}
		int32 Q = 0;
		if (U.SpawnLoc.X >= Ctr.X) Q += 1;
		if (U.SpawnLoc.Y >= Ctr.Y) Q += 2;
		DensQ[Q] += 1.f;
		if (U.Cls == TEXT("pickup_aa") || U.Cls == TEXT("aa_system") || U.Cls == TEXT("minigun"))
		{
			AAQ[Q] += 1.f;
		}
	}

	const FP6FpvSwarmSystem* FpvSys = Mgr->GetFpvSys();
	const FP6AirDefenseSystem* AdSys = Mgr->GetAirDefenseSys();
	const float FpvAmmo = FpvSys ? static_cast<float>(FpvSys->GetAmmo()) : 0.f;
	const float FpvAir = FpvSys ? static_cast<float>(FpvSys->GetActiveDroneCount()) : 0.f;
	const float FlareAct = (AdSys && AdSys->HasActiveFlare()) ? 1.f : 0.f;

	OutObs[0] = FMath::Clamp(Mgr->GetMatchTimerLeft() / 300.f, 0.f, 1.f);
	OutObs[1] = FMath::Clamp(HP / FMath::Max(1.f, MaxHP), 0.f, 1.f);
	OutObs[2] = FMath::Clamp((MinDistM - 680.f) / 200.f, -1.5f, 1.5f);
	OutObs[3] = bVisLocked ? 1.f : 0.f;
	OutObs[4] = (UnderFireTimer > 0.f) ? 1.f : 0.f;
	OutObs[5] = FlareAct;
	OutObs[6] = FMath::Sin(OrbitAngRad);
	OutObs[7] = FMath::Cos(OrbitAngRad);
	OutObs[8] = 1.f - FMath::Clamp(Mgr->GetArtyCooldownLeft() / 5.5f, 0.f, 1.f);
	OutObs[9] = FMath::Clamp(FpvAmmo / 12.f, 0.f, 1.f);
	OutObs[10] = FMath::Clamp(FpvAir / 8.f, 0.f, 1.f);
	OutObs[11] = static_cast<float>(DeadActive) / static_cast<float>(FMath::Max(1, TotActive));
	for (int32 q = 0; q < 4; ++q)
	{
		OutObs[12 + q] = FMath::Min(1.5f, AAQ[q] / 12.f);
		OutObs[16 + q] = FMath::Min(1.5f, DensQ[q] / 32.f);
	}
}

void FP6MothershipSystem::StepBotOrbit(float Dt)
{
	const FP6NativeConfig& Cfg = Mgr->GetConfig();
	const bool bThreat = (UnderFireTimer > 0.f) || bVisLocked;
	int32 MIdx = PpoMoveIdx;
	if (bThreat && HP < 175.f)
	{
		ReconDipLeft = 0.f;
		NextReconDipTime = FMath::Max(NextReconDipTime, BotTime + 26.f);
		MIdx = 0;
	}
	else if (ReconDipLeft > 0.f)
	{
		ReconDipLeft = FMath::Max(0.f, ReconDipLeft - Dt);
		MIdx = 2;
	}
	else if (BotTime >= NextReconDipTime)
	{
		ReconDipLeft = 7.5f;
		NextReconDipTime = BotTime + FMath::FRandRange(28.f, 34.f);
		MIdx = 2;
	}

	float AngSpd = 0.048f * OrbitDir;
	if (MIdx == 0)
	{
		OrbitRadiusCm = Cfg.MothershipRetreatRadiusM * 100.f;
		TargetAglM = Cfg.MothershipTargetAglM + 6.f;
		AngSpd = 0.046f * OrbitDir;
		BotStateRu = TEXT("PPO: +100м СКРЫТ.");
	}
	else if (MIdx == 2)
	{
		OrbitRadiusCm = Cfg.MothershipPatrolRadiusM * 100.f;
		TargetAglM = Cfg.MothershipTargetAglM - 6.f;
		AngSpd = 0.052f * OrbitDir;
		BotStateRu = TEXT("PPO: ДОЗОР 640м");
	}
	else if (MIdx == 3)
	{
		OrbitRadiusCm = Cfg.MothershipStandoffRadiusM * 100.f;
		TargetAglM = Cfg.MothershipTargetAglM;
		OrbitDir = 1.f;
		AngSpd = 0.072f;
		BotStateRu = TEXT("PPO: ОРБИТА ЧС");
	}
	else if (MIdx == 4)
	{
		OrbitRadiusCm = Cfg.MothershipStandoffRadiusM * 100.f;
		TargetAglM = Cfg.MothershipTargetAglM;
		OrbitDir = -1.f;
		AngSpd = -0.072f;
		BotStateRu = TEXT("PPO: ОРБИТА ПЧС");
	}
	else
	{
		OrbitRadiusCm = Cfg.MothershipStandoffRadiusM * 100.f;
		TargetAglM = Cfg.MothershipTargetAglM;
		BotStateRu = TEXT("PPO: СТАНДОФФ");
	}

	OrbitAngRad = FMath::Atan2(FMath::Sin(OrbitAngRad + AngSpd * Dt), FMath::Cos(OrbitAngRad + AngSpd * Dt));

	if ((BotFrameIdx & 3) == 1)
	{
		const FP6ScenarioData& Scen = Mgr->GetScenario();
		FVector2D MeanXY(0.f, 0.f);
		int32 Cnt = 0;
		for (const FP6GarrisonUnit& U : Scen.Units)
		{
			if (U.bAlive && U.Cls != TEXT("stugna_p"))
			{
				MeanXY += FVector2D(U.SpawnLoc.X, U.SpawnLoc.Y);
				++Cnt;
			}
		}
		if (Cnt > 0)
		{
			MeanXY /= static_cast<float>(Cnt);
			const FVector2D UDir(FMath::Cos(OrbitAngRad), FMath::Sin(OrbitAngRad));
			float BestProj = -1e18f;
			FVector2D BestXY = MeanXY;
			for (const FP6GarrisonUnit& U : Scen.Units)
			{
				if (!U.bAlive || U.Cls == TEXT("stugna_p")) continue;
				const float Pr = (U.SpawnLoc.X - MeanXY.X) * UDir.X + (U.SpawnLoc.Y - MeanXY.Y) * UDir.Y;
				if (Pr > BestProj)
				{
					BestProj = Pr;
					BestXY = FVector2D(U.SpawnLoc.X, U.SpawnLoc.Y);
				}
			}
			CachedAnchorXY = BestXY;
		}
		else
		{
			const FVector C = GetP6BaseCenterOffset(Mgr);
			CachedAnchorXY = FVector2D(C.X, C.Y);
		}
	}

	const float DesX = CachedAnchorXY.X + FMath::Cos(OrbitAngRad) * OrbitRadiusCm;
	const float DesY = CachedAnchorXY.Y + FMath::Sin(OrbitAngRad) * OrbitRadiusCm;
	const float DesZ = Mgr->FastGroundZ(DesX, DesY) + TargetAglM * 100.f;
	const FVector DesLoc(DesX, DesY, DesZ);

	FVector Delta = DesLoc - Loc;
	const float MaxSpd = (MIdx == 0) ? 3600.f : 2750.f;
	const float Follow = FMath::Min(1.f, ((MIdx == 0) ? 4.2f : 2.6f) * Dt);
	FVector Step = Delta * Follow;
	const float StepCap = MaxSpd * Dt;
	if (Step.SizeSquared() > StepCap * StepCap)
	{
		Step = Step.GetSafeNormal() * StepCap;
	}
	if (Delta.Size() < 1.f) Step = FVector::ZeroVector;
	Loc += Step;
	VelCmS = Step / FMath::Max(1e-3f, Dt);

	const FVector LookTarget = FVector(CachedAnchorXY.X, CachedAnchorXY.Y, DesZ - TargetAglM * 100.f);
	const float LookYaw = FMath::RadiansToDegrees(FMath::Atan2(LookTarget.Y - Loc.Y, LookTarget.X - Loc.X));
	BodyYawDeg = FRotator::NormalizeAxis(BodyYawDeg + FMath::FindDeltaAngleDegrees(BodyYawDeg, LookYaw) * FMath::Min(1.f, Dt * 2.5f));
	GimbalYawDeg = LookYaw;
	GimbalPitchDeg = FMath::Clamp((LookTarget + FVector(0.f, 0.f, 700.f) - Loc).Rotation().Pitch, -65.f, -4.f);
}

void FP6MothershipSystem::ScanBotSensor(int32 MaxTraces)
{
	UWorld* W = Mgr ? Mgr->GetWorldSafe() : nullptr;
	if (!W) return;
	const FP6ScenarioData& Scen = Mgr->GetScenario();
	FCollisionQueryParams QP(SCENE_QUERY_STAT(P6BotScan), false);
	QP.AddIgnoredActors(Mgr->GetWorldOnlyIgnoreActors());

	// 1) Check player spot (560m crouch / 780m stand)
	bool bPlayerCrouch = false;
	if (Mgr->IsPlayerAliveAndCrouching(bPlayerCrouch))
	{
		const FVector PLoc = Mgr->GetPlayerWorldLoc() + FVector(0.f, 0.f, bPlayerCrouch ? 85.f : 145.f);
		const float PDistCm = FVector::Dist(Loc, PLoc);
		const float MaxPlayerSpotCm = bPlayerCrouch ? 62000.f : 155000.f;
		FHitResult Hit;
		if (PDistCm <= MaxPlayerSpotCm && !W->LineTraceSingleByChannel(Hit, Loc, PLoc, ECC_Visibility, QP))
		{
			FP6LockedTarget* FoundP = LockedTargets.FindByPredicate([](const FP6LockedTarget& T) { return T.bIsPlayer; });
			if (FoundP)
			{
				FoundP->Loc = PLoc;
				FoundP->SeenTime = BotTime;
			}
			else
			{
				FP6LockedTarget NewP;
				NewP.bIsPlayer = true;
				NewP.Cls = TEXT("PLAYER_SOLDIER");
				NewP.LabelRu = TEXT("БОЕЦ (ВЫ)");
				NewP.Loc = PLoc;
				NewP.SeenTime = BotTime;
				NewP.Conf = 0.94f;
				LockedTargets.Add(NewP);
			}
		}
	}

	// 2) Budgeted garrison LOS scan (<= 1450 m)
	const int32 N = Scen.Units.Num();
	if (N == 0) return;
	int32 Traced = 0;
	for (int32 Step = 0; Step < N && Traced < MaxTraces; ++Step)
	{
		const int32 Idx = (SensorCursor++) % N;
		const FP6GarrisonUnit& U = Scen.Units[Idx];
		if (!U.bAlive || U.Cls == TEXT("stugna_p")) continue;
		const FVector TgtPt = U.SpawnLoc + FVector(0.f, 0.f, 110.f);
		if (FVector::DistSquared(Loc, TgtPt) > 145000.f * 145000.f) continue;

		++Traced;
		FHitResult Hit;
		if (!W->LineTraceSingleByChannel(Hit, Loc, TgtPt, ECC_Visibility, QP))
		{
			FP6LockedTarget* Found = LockedTargets.FindByPredicate([Idx](const FP6LockedTarget& T) { return !T.bIsPlayer && T.UnitId == Idx; });
			if (Found)
			{
				Found->Loc = U.SpawnLoc + FVector(0.f, 0.f, 65.f);
				Found->SeenTime = BotTime;
			}
			else
			{
				FP6LockedTarget Rec;
				Rec.UnitId = Idx;
				Rec.Cls = U.Cls;
				Rec.LabelRu = U.LabelRu;
				Rec.BKey = U.BKey;
				Rec.Surface = U.Surface;
				Rec.Loc = U.SpawnLoc + FVector(0.f, 0.f, 65.f);
				Rec.SeenTime = BotTime;
				Rec.WinNorm = U.WindowNormal2D;
				Rec.Conf = 0.88f;
				LockedTargets.Add(Rec);
			}
		}
	}
}

bool FP6MothershipSystem::TryCallBotArtillery(bool bPreferAA)
{
	if (!Mgr || Mgr->GetArtyCooldownLeft() > 0.f || LockedTargets.Num() == 0) return false;

	const bool bTestPpo80 = Mgr->IsHunterPpo80TestMode();
	FP6InfantryALifeSystem* Inf = Mgr->GetInfantrySys();
	const FVector PlayerLoc = Mgr->GetPlayerWorldLoc();

	FVector BestAim = LockedTargets[0].Loc;
	float BestScore = -1e9f;
	bool bFoundAny = false;
	for (const FP6LockedTarget& Cand : LockedTargets)
	{
		if (bTestPpo80)
		{
			if (Cand.bIsPlayer || FVector::Dist2D(Cand.Loc, PlayerLoc) < 4200.f) continue;
			if (Inf && Cand.UnitId >= 0 && Inf->IsUnitPausedInTest(Cand.UnitId)) continue;
		}
		float S = 0.f;
		for (const FP6LockedTarget& Other : LockedTargets)
		{
			if (bTestPpo80 && Inf && Other.UnitId >= 0 && Inf->IsUnitPausedInTest(Other.UnitId)) continue;
			if (FVector::DistSquared2D(Cand.Loc, Other.Loc) <= 2800.f * 2800.f)
			{
				float Wgt = 1.f;
				if (Other.bIsPlayer) Wgt = 2.4f;
				else if (bPreferAA && (Other.Cls == TEXT("pickup_aa") || Other.Cls == TEXT("aa_system") || Other.Cls == TEXT("minigun"))) Wgt = 2.8f;
				else if (!bPreferAA && Other.Cls == TEXT("soldier")) Wgt = 1.8f;
				S += Wgt;
			}
		}
		if (!bFoundAny || S > BestScore)
		{
			bFoundAny = true;
			BestScore = S;
			BestAim = Cand.Loc;
		}
	}
	if (!bFoundAny) return false;

	if (Mgr->RequestFireMission(BestAim, true))
	{
		++ArtyStrikesCalled;
		NextArtyTime = BotTime + 5.8f;
		AlertBannerRu = TEXT("БПЛА-МАТКА PPO НАВЕЛА АРТИЛЛЕРИЮ Д-30!");
		AlertTimerLeft = 4.2f;
		Mgr->PlaySound2DImmediate(TEXT("recon_mark"), 0.72f);
		return true;
	}
	return false;
}

bool FP6MothershipSystem::TryLaunchBotFpv(bool bPreferAA, int32 WantMax, int32 MinBatch)
{
	FP6FpvSwarmSystem* FpvSys = Mgr ? Mgr->GetFpvSys() : nullptr;
	const int32 Quota = Mgr->GetConfig().PlayerHunterFpvCount;
	const int32 ActiveHunters = FpvSys->GetActivePlayerHunterCount();
	const int32 ReserveForHunters = FMath::Max(0, Quota - ActiveHunters);
	if (!FpvSys || (FpvSys->GetAmmo() - ReserveForHunters) < MinBatch || FpvSys->GetLaunchCooldown() > 0.f || FpvSys->GetActiveDroneCount() >= 10 || LockedTargets.Num() == 0)
	{
		return false;
	}

	TArray<FP6LockedTarget> Sorted;
	FP6InfantryALifeSystem* Inf = Mgr->GetInfantrySys();
	const bool bFilterPaused = Mgr->IsHunterPpo80TestMode() && (Inf != nullptr);
	for (const FP6LockedTarget& T : LockedTargets)
	{
		if (T.bIsPlayer) continue;
		if (bFilterPaused && T.UnitId >= 0 && Inf->IsUnitPausedInTest(T.UnitId)) continue;
		Sorted.Add(T);
	}
	if (Sorted.Num() == 0)
	{
		for (const FP6LockedTarget& T : LockedTargets)
		{
			if (!T.bIsPlayer) Sorted.Add(T);
		}
	}
	if (Sorted.Num() == 0) return false;
	Sorted.Sort([bPreferAA](const FP6LockedTarget& A, const FP6LockedTarget& B)
	{
		auto Score = [bPreferAA](const FP6LockedTarget& T) -> float
		{
			const bool bIsAA = (T.Cls == TEXT("pickup_aa") || T.Cls == TEXT("aa_system") || T.Cls == TEXT("minigun"));
			if (bPreferAA) return bIsAA ? 4.5f : 1.1f;
			return (T.Cls == TEXT("soldier")) ? 2.6f : 1.5f;
		};
		return Score(A) > Score(B);
	});

	const int32 CanLaunch = FMath::Min3(WantMax, FMath::Max(0, 10 - FpvSys->GetActiveDroneCount() - ReserveForHunters), FMath::Max(0, FpvSys->GetAmmo() - ReserveForHunters));
	if (CanLaunch <= 0) return false;
	TArray<FP6LockedTarget> Batch;
	for (int32 i = 0; i < Sorted.Num() && Batch.Num() < CanLaunch; ++i)
	{
		if (!Sorted[i].bIsPlayer && FpvSys->HasActiveDroneTargetingUnit(Sorted[i].UnitId)) continue;
		Batch.Add(Sorted[i]);
	}
	for (int32 i = 0; Batch.Num() < CanLaunch && Sorted.Num() > 0; ++i)
	{
		Batch.Add(Sorted[i % Sorted.Num()]);
	}

	const int32 Launched = FpvSys->LaunchSalvo(Batch, TEXT("БПЛА-МАТКА PPO"), false);
	if (Launched > 0)
	{
		++FpvSalvosLaunched;
		NextFpvTime = BotTime + 11.5f;
		AlertBannerRu = FString::Printf(TEXT("МАТКА PPO ЗАПУСТИЛА РОЙ (%d FPV)!"), Launched);
		AlertTimerLeft = 4.2f;
		Mgr->PlaySound2DImmediate(TEXT("fpv_arm_beep"), 0.72f);
		return true;
	}
	return false;
}

bool FP6MothershipSystem::CheckRayHit(const FVector& Start, const FVector& End, FVector& OutHitLoc) const
{
	if (!IsDeployed()) return false;
	const FVector Closest = FMath::ClosestPointOnSegment(Loc, Start, End);
	if (FVector::DistSquared(Closest, Loc) <= 210.f * 210.f)
	{
		OutHitLoc = Closest;
		return true;
	}
	return false;
}

void FP6MothershipSystem::ApplyDamage(float Dmg, bool bFromPlayer, const FString& AttackerRu, const FString& WeaponTag)
{
	if (!IsDeployed()) return;
	UnderFireTimer = 4.0f;
	HP -= Dmg;
	if (HP <= 0.f)
	{
		HP = 0.f;
		++TimesShotDown;
		DownedRespawnTimer = bFromPlayer ? Mgr->GetConfig().MothershipRespawnPlayerS : Mgr->GetConfig().MothershipRespawnAAS;
		Mgr->SpawnAirBurstVFX(Loc, 0.95f);
		Mgr->ScheduleSound2D(TEXT("arty_bldg_boom_1"), 0.12f, 0.85f);
		Mgr->AddKillFeedExternal(AttackerRu, WeaponTag, TEXT("СБИТА МАТКА"), TEXT("БПЛА-МАТКА PPO"), true, true, true);
		if (bFromPlayer)
		{
			Mgr->IncrementPlayerMothershipKill();
		}
		SyncCarrierAndRackTransforms();
	}
}

bool FP6MothershipSystem::ProjectWorldToScreenNorm(const FVector& Pt, const FVector& CamLoc, const FRotator& CamRot, float FovDeg, float Aspect, FVector2D& OutUV)
{
	const FRotationMatrix RotMat(CamRot);
	const FVector Fwd = RotMat.GetScaledAxis(EAxis::X);
	const FVector Right = RotMat.GetScaledAxis(EAxis::Y);
	const FVector Up = RotMat.GetScaledAxis(EAxis::Z);
	const FVector Rel = Pt - CamLoc;
	const float Zf = FVector::DotProduct(Rel, Fwd);
	if (Zf < 25.f) return false;
	const float TanHalfH = FMath::Tan(FMath::DegreesToRadians(0.5f * FovDeg));
	const float TanHalfV = TanHalfH / FMath::Max(0.5f, Aspect);
	const float Xr = FVector::DotProduct(Rel, Right);
	const float Yu = FVector::DotProduct(Rel, Up);
	OutUV.X = 0.5f + 0.5f * (Xr / (Zf * TanHalfH));
	OutUV.Y = 0.5f - 0.5f * (Yu / (Zf * TanHalfV));
	return (OutUV.X >= 0.02f && OutUV.X <= 0.98f && OutUV.Y >= 0.04f && OutUV.Y <= 0.96f);
}

void FP6MothershipSystem::UpdateOpticalDetections(int32 ResX, int32 ResY)
{
	OpticalBoxes.Reset();
	bP6DistrictLocked = false;
	if (!Mgr || !IsDeployed()) return;
	UWorld* W = Mgr->GetWorldSafe();
	if (!W) return;

	if (GEngine && GEngine->GameViewport)
	{
		FVector2D VSize = FVector2D::ZeroVector;
		GEngine->GameViewport->GetViewportSize(VSize);
		if (VSize.X >= 64.f && VSize.Y >= 64.f)
		{
			ResX = FMath::RoundToInt(VSize.X);
			ResY = FMath::RoundToInt(VSize.Y);
		}
	}

	const float Fov = GetCurFOV();
	const float Aspect = static_cast<float>(FMath::Max(1, ResX)) / static_cast<float>(FMath::Max(1, ResY));
	const FRotator CamRot = GetGimbalRot();
	FCollisionQueryParams QP(SCENE_QUERY_STAT(P6OpticalDetect), false);
	QP.AddIgnoredActors(Mgr->GetWorldOnlyIgnoreActors());

	// District P6 bounding indicator
	const FVector P6C = GetP6BaseCenterOffset(Mgr) + FVector(0.f, 0.f, 400.f);
	FVector2D P6UV;
	if (ProjectWorldToScreenNorm(P6C, Loc, CamRot, Fov, Aspect, P6UV))
	{
		bP6DistrictLocked = true;
		FP6OpticalBox DBox;
		DBox.Cls = TEXT("district_p6");
		DBox.LabelRu = TEXT("РАЙОН №6 (ПРИПЯТЬ)");
		DBox.Conf = 0.96f;
		DBox.UVMin = FVector2D(0.06f, 0.14f);
		DBox.UVMax = FVector2D(0.94f, 0.88f);
		DBox.WorldLoc = P6C;
		DBox.bIsP6District = true;
		OpticalBoxes.Add(DBox);
	}

	const FP6ScenarioData& Scen = Mgr->GetScenario();
	// Buildings in view
	for (const auto& Kv : Scen.Buildings)
	{
		const FP6BuildingDesc& B = Kv.Value;
		const FVector Ctr = 0.5f * (B.BoxMin + B.BoxMax);
		FVector2D UV;
		if (!ProjectWorldToScreenNorm(Ctr, Loc, CamRot, Fov, Aspect, UV)) continue;
		const float DistCm = FMath::Max(2000.f, FVector::Dist(Loc, Ctr));
		const float HalfW = FMath::Clamp(0.055f * (86.f / Fov) * (45000.f / DistCm), 0.028f, 0.18f);
		const float HalfH = HalfW * 0.85f;
		FP6OpticalBox Box;
		Box.Cls = B.bIsResidential ? (B.NumWings <= 1 ? TEXT("highrise_9") : TEXT("wide_building")) : TEXT("key_building");
		Box.LabelRu = B.TitleRu;
		Box.Conf = 0.91f;
		Box.UVMin = FVector2D(UV.X - HalfW, UV.Y - HalfH);
		Box.UVMax = FVector2D(UV.X + HalfW, UV.Y + HalfH);
		Box.WorldLoc = Ctr;
		OpticalBoxes.Add(Box);
	}

	// Visible garrison units (distance & zoom gated for small targets)
	const float MaxSpotSmallM = (bThermalFLIR ? 960.f : 310.f * FMath::Clamp(CurZoom, 1.f, 10.f));
	int32 LosCount = 0;
	for (int32 i = 0; i < Scen.Units.Num(); ++i)
	{
		const FP6GarrisonUnit& U = Scen.Units[i];
		if (!U.bAlive) continue;
		const FVector Pt = U.SpawnLoc + FVector(0.f, 0.f, 85.f);
		const float DistM = FVector::Dist(Loc, Pt) * 0.01f;
		const bool bVehicle = (U.Cls == TEXT("pickup_aa") || U.Cls == TEXT("aa_system") || U.Cls == TEXT("minigun"));
		const float LimitM = bVehicle ? 1450.f : MaxSpotSmallM;
		if (DistM > LimitM) continue;

		FVector2D UV;
		if (!ProjectWorldToScreenNorm(Pt, Loc, CamRot, Fov, Aspect, UV)) continue;
		if (LosCount < 42)
		{
			++LosCount;
			FHitResult Hit;
			if (W->LineTraceSingleByChannel(Hit, Loc, Pt + FVector(0.f, 0.f, 35.f), ECC_Visibility, QP)) continue;
		}
		const float HalfSz = FMath::Clamp((bVehicle ? 0.022f : 0.013f) * FMath::Clamp(CurZoom, 1.f, 8.f) * (650.f / FMath::Max(120.f, DistM)), 0.010f, 0.065f);
		FP6OpticalBox Box;
		Box.Cls = U.Cls;
		Box.LabelRu = U.LabelRu;
		Box.Conf = FMath::Clamp(0.95f - DistM / 2800.f, 0.62f, 0.96f);
		Box.UVMin = FVector2D(UV.X - HalfSz, UV.Y - HalfSz * 1.25f);
		Box.UVMax = FVector2D(UV.X + HalfSz, UV.Y + HalfSz * 1.25f);
		Box.WorldLoc = U.SpawnLoc + FVector(0.f, 0.f, 60.f);
		Box.UnitId = i;
		Box.bIsTargetable = (U.Cls != TEXT("stugna_p"));
		Box.DistM = DistM;
		OpticalBoxes.Add(Box);
		if (OpticalBoxes.Num() >= 64) break;
	}

	// Player detection in Mothership optics & AI sensor
	bool bPlayerCrouch = false;
	if (Mgr->IsPlayerAliveAndCrouching(bPlayerCrouch))
	{
		const FVector FeetLoc = Mgr->GetPlayerWorldLoc();
		const FVector TracePt = FeetLoc + FVector(0.f, 0.f, bPlayerCrouch ? 85.f : 145.f);
		const FVector CenterPt = FeetLoc + FVector(0.f, 0.f, bPlayerCrouch ? 62.f : 92.f);
		const float PDistM = FVector::Dist(Loc, TracePt) * 0.01f;
		const float AiLimitM = bPlayerCrouch ? 620.f : 1250.f;
		const float OptLimitM = bThermalFLIR ? 960.f : FMath::Max(AiLimitM, 310.f * FMath::Clamp(CurZoom, 1.f, 10.f));
		FVector2D CenterUV;
		if (PDistM <= OptLimitM && ProjectWorldToScreenNorm(CenterPt, Loc, CamRot, Fov, Aspect, CenterUV))
		{
			FHitResult Hit;
			if (!W->LineTraceSingleByChannel(Hit, Loc, TracePt, ECC_Visibility, QP))
			{
				const FVector HeadPt = FeetLoc + FVector(0.f, 0.f, bPlayerCrouch ? 128.f : 184.f);
				const FVector FootPt = FeetLoc - FVector(0.f, 0.f, 6.f);
				FVector2D HeadUV = CenterUV, FootUV = CenterUV;
				ProjectWorldToScreenNorm(HeadPt, Loc, CamRot, Fov, Aspect, HeadUV);
				ProjectWorldToScreenNorm(FootPt, Loc, CamRot, Fov, Aspect, FootUV);
				const float HalfH = FMath::Clamp(0.54f * FMath::Abs(FootUV.Y - HeadUV.Y), 0.018f, 0.16f);
				const float HalfW = FMath::Clamp((0.66f * HalfH) / FMath::Max(1.0f, Aspect), 0.013f, 0.11f);

				FP6OpticalBox PBox;
				PBox.Cls = TEXT("player_soldier");
				PBox.LabelRu = bPlayerCrouch ? TEXT("БОЕЦ-ИГРОК (ВЫ • ПРИСЕД)") : TEXT("БОЕЦ-ИГРОК (ВЫ • АК-47)");
				PBox.Conf = FMath::Clamp(0.97f - PDistM / 3200.f, 0.78f, 0.96f);
				PBox.UVMin = FVector2D(CenterUV.X - HalfW, CenterUV.Y - HalfH);
				PBox.UVMax = FVector2D(CenterUV.X + HalfW, CenterUV.Y + HalfH);
				PBox.WorldLoc = CenterPt;
				PBox.UnitId = -2;
				PBox.bIsPlayer = true;
				PBox.bAiSensorLocked = IsPlayerLockedByBot() || (PDistM <= AiLimitM);
				PBox.bIsTargetable = true;
				PBox.DistM = PDistM;
				OpticalBoxes.Add(PBox);
			}
		}
	}
}

void FP6MothershipSystem::CallPlayerArtilleryAtCrosshair(const APlayerController* PC)
{
	if (!Mgr || !IsDeployed()) return;
	UWorld* W = Mgr->GetWorldSafe();
	if (!W) return;
	const FRotationMatrix RMat(GetGimbalRot());
	const FVector Dir = RMat.GetScaledAxis(EAxis::X);
	FCollisionQueryParams QP(SCENE_QUERY_STAT(P6ReconArtyRay), true);
	QP.AddIgnoredActors(Mgr->GetWorldOnlyIgnoreActors());

	FHitResult Hit;
	FVector AimPt = Loc + Dir * 70000.f;
	if (W->LineTraceSingleByChannel(Hit, Loc + Dir * 120.f, Loc + Dir * 180000.f, ECC_Visibility, QP))
	{
		AimPt = Hit.ImpactPoint;
	}
	else
	{
		// Fallback to center-nearest optical target box
		float BestD2 = 1e9f;
		for (const FP6OpticalBox& B : OpticalBoxes)
		{
			if (!B.bIsTargetable) continue;
			const FVector2D C = 0.5f * (B.UVMin + B.UVMax);
			const float D2 = FVector2D::DistSquared(C, FVector2D(0.5f, 0.5f));
			if (D2 < BestD2)
			{
				BestD2 = D2;
				AimPt = B.WorldLoc;
			}
		}
	}
	Mgr->RequestFireMission(AimPt, false);
}

int32 FP6MothershipSystem::LaunchPlayerFpvSalvo(const APlayerController* PC)
{
	if (!Mgr || !IsDeployed()) return 0;
	FP6FpvSwarmSystem* FpvSys = Mgr->GetFpvSys();
	if (!FpvSys || FpvSys->GetAmmo() <= 0) return 0;

	UpdateOpticalDetections(1440, 900);
	TArray<FP6LockedTarget> Batch;
	const FP6ScenarioData& Scen = Mgr->GetScenario();
	for (const FP6OpticalBox& B : OpticalBoxes)
	{
		if (!B.bIsTargetable || !Scen.Units.IsValidIndex(B.UnitId)) continue;
		const FP6GarrisonUnit& U = Scen.Units[B.UnitId];
		if (!U.bAlive) continue;
		FP6LockedTarget T;
		T.UnitId = B.UnitId;
		T.Cls = U.Cls;
		T.LabelRu = U.LabelRu;
		T.BKey = U.BKey;
		T.Surface = U.Surface;
		T.Loc = U.SpawnLoc + FVector(0.f, 0.f, 65.f);
		T.WinNorm = U.WindowNormal2D;
		T.Conf = B.Conf;
		Batch.Add(T);
		if (Batch.Num() >= 8) break;
	}

	if (Batch.Num() == 0)
	{
		// Single manual laser-point dive under gimbal crosshair
		UWorld* W = Mgr->GetWorldSafe();
		const FVector Dir = FRotationMatrix(GetGimbalRot()).GetScaledAxis(EAxis::X);
		FCollisionQueryParams QP(SCENE_QUERY_STAT(P6ReconFpvManual), true);
		QP.AddIgnoredActors(Mgr->GetWorldOnlyIgnoreActors());
		FHitResult Hit;
		FVector Pt = Loc + Dir * 65000.f;
		if (W && W->LineTraceSingleByChannel(Hit, Loc + Dir * 120.f, Loc + Dir * 160000.f, ECC_Visibility, QP))
		{
			Pt = Hit.ImpactPoint;
		}
		FP6LockedTarget T;
		T.UnitId = -1;
		T.Cls = TEXT("manual");
		T.LabelRu = TEXT("Точка лазера");
		T.Loc = Pt;
		Batch.Add(T);
	}

	const int32 Launched = FpvSys->LaunchSalvo(Batch, TEXT("ИГРОК (FPV)"), true);
	if (Launched > 0)
	{
		Mgr->PlaySound2DImmediate(TEXT("fpv_arm_beep"), 0.8f);
		Mgr->SetStatusBanner(FString::Printf(TEXT("ЗАПУЩЕН РОЙ КАМИКАДЗЕ: %d FPV! ([3] — ОЧКИ)"), Launched), 3.0f);
	}
	return Launched;
}

void FP6MothershipSystem::AimGimbalAtP6Center()
{
	const FVector Target = GetP6BaseCenterOffset(Mgr) + FVector(0.f, 0.f, 750.f);
	const FRotator R = (Target - Loc).Rotation();
	GimbalYawDeg = R.Yaw;
	GimbalPitchDeg = FMath::Clamp(R.Pitch, -65.f, -4.f);
}

void FP6MothershipSystem::AimGimbalAtWorldPoint(const FVector& TargetWorldPt)
{
	const FRotator R = (TargetWorldPt - Loc).Rotation();
	GimbalYawDeg = R.Yaw;
	GimbalPitchDeg = FMath::Clamp(R.Pitch, -85.f, 5.f);
}

void FP6MothershipSystem::SetZoomImmediate(float NewZoom)
{
	const float Z = FMath::Clamp(NewZoom, 1.0f, 10.0f);
	TargetZoom = Z;
	CurZoom = Z;
}

void FP6MothershipSystem::SetPoseForReconCapture(const FVector& NewLoc, const FVector& LookAtPt, float NewZoom)
{
	Loc = NewLoc;
	VelCmS = FVector::ZeroVector;
	const FRotator R = (LookAtPt - Loc).Rotation();
	BodyYawDeg = R.Yaw;
	GimbalYawDeg = R.Yaw;
	GimbalPitchDeg = FMath::Clamp(R.Pitch, -85.f, 5.f);
	SetZoomImmediate(NewZoom);

	TArray<float> Obs;
	BuildPpoObs(Obs, LastMinBotDistM);
	int32 Am = 1, As = 5;
	float Val = 0.f;
	Policy.Infer(Obs, Mgr ? Mgr->GetConfig().PpoSampleTemp : 0.35f, Am, As, Val);
	PpoMoveIdx = Am;
	PpoStrikeIdx = As;
	PpoValue = Val;
	if (Policy.GetMoveNamesRu().IsValidIndex(Am)) PpoMoveRu = Policy.GetMoveNamesRu()[Am];
	if (Policy.GetStrikeNamesRu().IsValidIndex(As)) PpoStrikeRu = Policy.GetStrikeNamesRu()[As];

	ScanBotSensor(24);
	SyncCarrierAndRackTransforms();
}

bool FP6MothershipSystem::IsPlayerLockedByBot() const
{
	return LockedTargets.ContainsByPredicate([](const FP6LockedTarget& T) { return T.bIsPlayer; });
}

bool FP6MothershipSystem::GetPlayerSensorStatus(float& OutDistM, float& OutLimitM, bool& bOutHasLOS, bool& bOutCrouching, bool& bOutAiLocked) const
{
	OutDistM = 0.f;
	OutLimitM = 780.f;
	bOutHasLOS = false;
	bOutCrouching = false;
	bOutAiLocked = IsPlayerLockedByBot();
	if (!Mgr || !IsDeployed() || !Mgr->IsPlayerAliveAndCrouching(bOutCrouching))
	{
		return false;
	}
	const FVector PLoc = Mgr->GetPlayerWorldLoc() + FVector(0.f, 0.f, bOutCrouching ? 85.f : 145.f);
	OutDistM = FVector::Dist(Loc, PLoc) * 0.01f;
	OutLimitM = bOutCrouching ? 620.f : 1550.f;
	if (UWorld* W = Mgr->GetWorldSafe())
	{
		FCollisionQueryParams QP(SCENE_QUERY_STAT(P6PlayerSensorHud), false);
		QP.AddIgnoredActors(Mgr->GetWorldOnlyIgnoreActors());
		FHitResult Hit;
		bOutHasLOS = !W->LineTraceSingleByChannel(Hit, Loc, PLoc, ECC_Visibility, QP);
	}
	if (OutDistM <= OutLimitM && bOutHasLOS)
	{
		bOutAiLocked = true;
	}
	return true;
}

void FP6MothershipSystem::NotifyPlayerAcousticCue(const FVector& CueWorldLoc)
{
	LastKnownPlayerLoc = CueWorldLoc;
	bHasLastKnownPlayerLoc = true;
	LastPlayerSeenBotTime = BotTime;
}

void FP6MothershipSystem::UpdatePlayerSightingState(float Dt)
{
	if (!Mgr || !IsDeployed())
	{
		bPlayerInSightNow = false;
		return;
	}
	UWorld* W = Mgr->GetWorldSafe();
	if (!W) return;

	PlayerSightingProbeTimer += Dt;
	if (PlayerSightingProbeTimer >= 0.20f)
	{
		const float StepS = PlayerSightingProbeTimer;
		PlayerSightingProbeTimer = 0.f;

		bool bCrouch = false;
		bool bVisibleNow = false;
		float DistCm = 999999.f;
		FVector FeetLoc = Mgr->GetPlayerWorldLoc();
		if (Mgr->IsPlayerAliveAndCrouching(bCrouch))
		{
			const FVector TracePt = FeetLoc + FVector(0.f, 0.f, bCrouch ? 85.f : 145.f);
			DistCm = FVector::Dist(Loc, TracePt);
			const float MaxSpotCm = bCrouch ? 62000.f : 155000.f;
			if (DistCm <= MaxSpotCm)
			{
				FCollisionQueryParams QP(SCENE_QUERY_STAT(P6MothershipPlayerSpot), false);
				QP.AddIgnoredActors(Mgr->GetWorldOnlyIgnoreActors());
				FHitResult Hit;
				bVisibleNow = !W->LineTraceSingleByChannel(Hit, Loc, TracePt, ECC_Visibility, QP);
			}
		}

		bPlayerInSightNow = bVisibleNow;
		if (bVisibleNow)
		{
			if (bHasLastKnownPlayerLoc && StepS > 0.01f && StepS < 1.0f)
			{
				const FVector VelEst = (FeetLoc - PrevTrackedPlayerLoc) / StepS;
				LastKnownPlayerVel = FVector(FMath::Clamp(VelEst.X, -800.f, 800.f), FMath::Clamp(VelEst.Y, -800.f, 800.f), 0.f);
			}
			PrevTrackedPlayerLoc = FeetLoc;
			LastKnownPlayerLoc = FeetLoc;
			bHasLastKnownPlayerLoc = true;
			LastPlayerSeenBotTime = BotTime;
			PlayerLostSightTimer = 0.f;

			// Upsert player into LockedTargets so D-30 & HUD track player lock
			FP6LockedTarget* FoundP = LockedTargets.FindByPredicate([](const FP6LockedTarget& T) { return T.bIsPlayer; });
			if (FoundP)
			{
				FoundP->Loc = FeetLoc + FVector(0.f, 0.f, bCrouch ? 85.f : 145.f);
				FoundP->SeenTime = BotTime;
			}
			else
			{
				FP6LockedTarget NewP;
				NewP.bIsPlayer = true;
				NewP.Cls = TEXT("PLAYER_SOLDIER");
				NewP.LabelRu = TEXT("БОЕЦ (ВЫ)");
				NewP.Loc = FeetLoc + FVector(0.f, 0.f, bCrouch ? 85.f : 145.f);
				NewP.SeenTime = BotTime;
				NewP.Conf = 0.94f;
				LockedTargets.Add(NewP);
			}

			if (!bPlayerSightingEpisodeOpen)
			{
				bPlayerSightingEpisodeOpen = true;
				++PlayerSpottedCount;
				FP6PlayerSightingRecord Rec;
				Rec.Index = PlayerSpottedCount;
				Rec.StartTimeS = Mgr->GetSimTime();
				Rec.EndTimeS = Mgr->GetSimTime();
				Rec.StartDistM = DistCm * 0.01f;
				Rec.bCrouched = bCrouch;
				PlayerSightingHistory.Add(Rec);
				NextHunterDispatchTime = FMath::Min(NextHunterDispatchTime, BotTime + 0.35f);
			}
			else if (PlayerSightingHistory.Num() > 0)
			{
				PlayerSightingHistory.Last().EndTimeS = Mgr->GetSimTime();
			}
		}
		else
		{
			PlayerLostSightTimer += StepS;
			if (PlayerLostSightTimer >= 1.6f)
			{
				bPlayerSightingEpisodeOpen = false;
			}
		}
	}

	if (bPlayerInSightNow)
	{
		PlayerVisibleTotalS += Dt;
	}
}

void FP6MothershipSystem::TryDispatchPlayerHunters()
{
	if (!Mgr || !IsDeployed() || !bBotControlled) return;
	const int32 Quota = Mgr->GetConfig().PlayerHunterFpvCount;
	if (Quota <= 0 || BotTime < NextHunterDispatchTime) return;
	FP6FpvSwarmSystem* FpvSys = Mgr->GetFpvSys();
	if (!FpvSys || FpvSys->GetAmmo() <= 0 || FpvSys->GetActiveDroneCount() >= 10) return;

	TArray<int32> MissingSlots;
	FpvSys->GetMissingPlayerHunterSlots(Quota, MissingSlots);
	if (MissingSlots.Num() == 0) return;

	if (PlayerSpottedCount == 0 && !bHasLastKnownPlayerLoc && BotTime < Mgr->GetConfig().PlayerHunterFirstDispatchS)
	{
		return;
	}

	FVector SearchOrigin = GetP6BaseCenterOffset(Mgr);
	if (bPlayerInSightNow)
	{
		SearchOrigin = LastKnownPlayerLoc;
	}
	else if (bHasLastKnownPlayerLoc)
	{
		const float LeadS = FMath::Clamp(BotTime - LastPlayerSeenBotTime, 0.f, 3.5f);
		SearchOrigin = LastKnownPlayerLoc + FVector(LastKnownPlayerVel.X, LastKnownPlayerVel.Y, 0.f) * LeadS;
	}
	else
	{
		const FP6ScenarioData& Scen = Mgr->GetScenario();
		static const TCHAR* SectorKeys[] = { TEXT("res_78"), TEXT("universam"), TEXT("res_81a"), TEXT("svetlyachok") };
		const int32 Idx = (HunterSearchSectorCursor++) % 4;
		if (const FP6BuildingDesc* B = Scen.Buildings.Find(SectorKeys[Idx]))
		{
			SearchOrigin = FVector(B->CenterWorld.X, B->CenterWorld.Y, Mgr->FastGroundZ(B->CenterWorld.X, B->CenterWorld.Y));
		}
	}

	const int32 Launched = FpvSys->LaunchPlayerHunters(MissingSlots, SearchOrigin, bPlayerInSightNow);
	if (Launched > 0)
	{
		++FpvSalvosLaunched;
		NextHunterDispatchTime = (FpvSys->GetActivePlayerHunterCount() >= Quota)
			? (BotTime + Mgr->GetConfig().PlayerHunterReplenishS)
			: (BotTime + 4.5f);
		AlertBannerRu = FString::Printf(TEXT("МАТКА ВЫДЕЛИЛА %d/%d FPV-ОХОТНИКА НА ПОИСК ИГРОКА!"),
			FpvSys->GetActivePlayerHunterCount(), Quota);
		AlertTimerLeft = 4.2f;
		Mgr->PlaySound2DImmediate(TEXT("fpv_arm_beep"), 0.78f);
	}
}

void FP6MothershipSystem::SetReconCamActive(bool bActive)
{
	if (bReconCamActive != bActive)
	{
		bReconCamActive = bActive;
		SyncCarrierAndRackTransforms();
	}
}

void FP6MothershipSystem::ForceMoveToStandoff(float DistM)
{
	ComputeSpawnPose(Loc, BodyYawDeg, DistM);
	AimGimbalAtP6Center();
	SyncCarrierAndRackTransforms();
}

int32 FP6MothershipSystem::LaunchStandardBotSalvoForTest(int32 Count)
{
	if (!Mgr || Count <= 0) return 0;
	bDeployed = true;
	DownedRespawnTimer = 0.f;
	HP = MaxHP;
	SyncCarrierAndRackTransforms();
	ScanBotSensor(24);

	FP6FpvSwarmSystem* FpvSys = Mgr->GetFpvSys();
	FP6InfantryALifeSystem* Inf = Mgr->GetInfantrySys();
	if (!FpvSys) return 0;

	const FP6ScenarioData& Scen = Mgr->GetScenario();
	TArray<FP6LockedTarget> ActiveAA;
	TArray<FP6LockedTarget> ActiveInf;
	TArray<FP6LockedTarget> FallbackAny;

	for (int32 i = 0; i < Scen.Units.Num(); ++i)
	{
		const FP6GarrisonUnit& U = Scen.Units[i];
		if (!U.bAlive || U.Cls == TEXT("stugna_p")) continue;

		FP6LockedTarget Rec;
		Rec.UnitId = i;
		Rec.bIsPlayer = false;
		Rec.Cls = U.Cls;
		Rec.LabelRu = U.LabelRu;
		Rec.BKey = U.BKey;
		Rec.Surface = U.Surface;
		Rec.Loc = U.SpawnLoc + FVector(0.f, 0.f, 65.f);
		Rec.SeenTime = BotTime;
		Rec.WinNorm = U.WindowNormal2D;
		Rec.Conf = 0.92f;
		FallbackAny.Add(Rec);

		if (Inf && Inf->IsUnitPausedInTest(i)) continue;
		const bool bIsAA = (U.Cls == TEXT("pickup_aa") || U.Cls == TEXT("aa_system") || U.Cls == TEXT("minigun"));
		if (bIsAA) ActiveAA.Add(Rec);
		else ActiveInf.Add(Rec);
	}

	TArray<FP6LockedTarget> Pool = ActiveAA;
	Pool.Append(ActiveInf);
	if (Pool.Num() == 0) Pool = FallbackAny;
	if (Pool.Num() == 0) return 0;

	TArray<FP6LockedTarget> Batch;
	const int32 Offset = FpvSalvosLaunched * 3;
	for (int32 k = 0; k < Count; ++k)
	{
		Batch.Add(Pool[(Offset + k) % Pool.Num()]);
	}

	const int32 Launched = FpvSys->LaunchSalvo(Batch, TEXT("БПЛА-МАТКА PPO"), false);
	if (Launched > 0)
	{
		++FpvSalvosLaunched;
		NextFpvTime = BotTime + 9.5f;
	}
	return Launched;
}

bool FP6MothershipSystem::ForceAttackCycle(bool bIncludePlayer)
{
	ScanBotSensor(8);
	if (bIncludePlayer && Mgr)
	{
		bool bCr = false;
		if (Mgr->IsPlayerAliveAndCrouching(bCr))
		{
			FP6LockedTarget P;
			P.bIsPlayer = true;
			P.Cls = TEXT("PLAYER_SOLDIER");
			P.LabelRu = TEXT("БОЕЦ (ВЫ)");
			P.Loc = Mgr->GetPlayerWorldLoc() + FVector(0.f, 0.f, 100.f);
			P.SeenTime = BotTime;
			P.Conf = 0.95f;
			LockedTargets.RemoveAll([](const FP6LockedTarget& X) { return X.bIsPlayer; });
			LockedTargets.Insert(P, 0);
		}
	}
	const bool bA = TryCallBotArtillery(true);
	const bool bF = TryLaunchBotFpv(true, 6, 1);
	return bA || bF;
}

void FP6MothershipSystem::UpdateOpticalDetectionsForVerify(int32 ResX, int32 ResY)
{
	UpdateOpticalDetections(ResX, ResY);
}
