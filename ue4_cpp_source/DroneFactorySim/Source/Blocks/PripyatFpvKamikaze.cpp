#include "PripyatFpvKamikaze.h"
#include "PripyatP6CombatManager.h"

#include "Components/AudioComponent.h"
#include "Components/StaticMeshComponent.h"
#include "Dom/JsonObject.h"
#include "Engine/StaticMesh.h"
#include "Engine/StaticMeshActor.h"
#include "Engine/World.h"
#include "EngineUtils.h"
#include "Misc/FileHelper.h"
#include "Serialization/JsonReader.h"
#include "Serialization/JsonSerializer.h"
#include "Sound/SoundAttenuation.h"
#include "Sound/SoundBase.h"
#include <cmath>

bool FHunterPPOPolicy::ParseDenseLayer(const TSharedPtr<FJsonObject>& Obj, FPpoDenseLayer& OutLayer, bool bDefaultTanh)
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

bool FHunterPPOPolicy::LoadFromDisk(FString& OutResolvedPath)
{
	bLoaded = false;
	OutResolvedPath = FP6NativeConfig::ResolveExternalOrBundledPath(TEXT("hunter_ppo_policy.json"));
	if (OutResolvedPath.IsEmpty()) return false;

	FString RawJson;
	if (!FFileHelper::LoadFileToString(RawJson, *OutResolvedPath)) return false;

	TSharedPtr<FJsonObject> Root;
	TSharedRef<TJsonReader<>> Reader = TJsonReaderFactory<>::Create(RawJson);
	if (!FJsonSerializer::Deserialize(Reader, Root) || !Root.IsValid()) return false;

	FString Fmt;
	if (!Root->TryGetStringField(TEXT("format"), Fmt) || Fmt != TEXT("HunterPPO_v1")) return false;
	double OD = 22.0;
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

	const TSharedPtr<FJsonObject>* NObj = nullptr;
	const TSharedPtr<FJsonObject>* FObj = nullptr;
	const TSharedPtr<FJsonObject>* VObj = nullptr;
	if (!Root->TryGetObjectField(TEXT("head_nav"), NObj) || !ParseDenseLayer(*NObj, HeadNav, false)) return false;
	if (!Root->TryGetObjectField(TEXT("head_flight"), FObj) || !ParseDenseLayer(*FObj, HeadFlight, false)) return false;
	if (!Root->TryGetObjectField(TEXT("head_value"), VObj) || !ParseDenseLayer(*VObj, HeadValue, false)) return false;

	NavNamesRu.Reset();
	FlightNamesRu.Reset();
	const TArray<TSharedPtr<FJsonValue>>* Arr = nullptr;
	if (Root->TryGetArrayField(TEXT("nav_names_ru"), Arr) && Arr)
	{
		for (const auto& X : *Arr) NavNamesRu.Add(X->AsString());
	}
	if (NavNamesRu.Num() < 7)
	{
		NavNamesRu = {
			TEXT("ОБХОД ПВО В ТЕНИ ДОМОВ"),
			TEXT("ПОИСК ФАСАДА И ОКОН"),
			TEXT("ВХОД В ПОДЪЕЗД / ОКНО"),
			TEXT("ЛЕСТНИЦА ВВЕРХ (+1 ЭТ.)"),
			TEXT("ЛЕСТНИЦА ВНИЗ (-1 ЭТ.)"),
			TEXT("ОСМОТР КОМНАТ / 2-Й ПОДЪЕЗД"),
			TEXT("ТЕРМИНАЛЬНАЯ АТАКА ГГ"),
		};
	}
	if (Root->TryGetArrayField(TEXT("flight_names_ru"), Arr) && Arr)
	{
		for (const auto& X : *Arr) FlightNamesRu.Add(X->AsString());
	}
	if (FlightNamesRu.Num() < 4)
	{
		FlightNamesRu = {
			TEXT("НИЗКИЙ ПРОФИЛЬ У СТЕН"),
			TEXT("ЗМЕЙКА ОТ ПВО (>26 М/С)"),
			TEXT("ТОЧНЫЙ ВНУТРИДОМОВОЙ (9 М/С)"),
			TEXT("ФОРСАЖ ПЕРЕХВАТА (36 М/С)"),
		};
	}

	bLoaded = (Layers.Num() > 0 && HeadNav.OutDim == 7 && HeadFlight.OutDim == 4 && HeadValue.OutDim == 1);
	return bLoaded;
}

void FHunterPPOPolicy::ForwardDense(const FPpoDenseLayer& L, const TArray<float>& In, TArray<float>& Out)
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

int32 FHunterPPOPolicy::SampleOrArgmax(const TArray<float>& Logits, float Temp)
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

void FHunterPPOPolicy::Infer(const TArray<float>& Obs, float Temp, int32& OutNavIdx, int32& OutFlightIdx, float& OutValue) const
{
	if (!bLoaded)
	{
		OutNavIdx = 0;
		OutFlightIdx = 1;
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
	TArray<float> Ln, Lf, Val;
	ForwardDense(HeadNav, A, Ln);
	ForwardDense(HeadFlight, A, Lf);
	ForwardDense(HeadValue, A, Val);
	OutNavIdx = SampleOrArgmax(Ln, Temp);
	OutFlightIdx = SampleOrArgmax(Lf, Temp);
	OutValue = Val.Num() > 0 ? Val[0] : 0.f;
}

FVector FFpvAcroQuadState::RotAxis(const FVector& V, const FVector& Axis, float AngleRad)
{
	if (FMath::Abs(AngleRad) < 1e-7f) return V;
	const float C = FMath::Cos(AngleRad);
	const float S = FMath::Sin(AngleRad);
	const float K = FVector::DotProduct(Axis, V) * (1.f - C);
	const FVector Cr = FVector::CrossProduct(Axis, V);
	return V * C + Cr * S + Axis * K;
}

void FFpvAcroQuadState::BasisFromRPY(float RollDeg, float PitchDeg, float YawDeg, FVector& OutFwd, FVector& OutRight, FVector& OutUp)
{
	const float Cy = FMath::Cos(FMath::DegreesToRadians(YawDeg)), Sy = FMath::Sin(FMath::DegreesToRadians(YawDeg));
	const float Cp = FMath::Cos(FMath::DegreesToRadians(PitchDeg)), Sp = FMath::Sin(FMath::DegreesToRadians(PitchDeg));
	const float Cr = FMath::Cos(FMath::DegreesToRadians(RollDeg)), Sr = FMath::Sin(FMath::DegreesToRadians(RollDeg));
	const FVector Fwd0(Cy * Cp, Sy * Cp, Sp);
	const FVector RightLvl(-Sy, Cy, 0.f);
	const FVector UpLvl(-Cy * Sp, -Sy * Sp, Cp);
	OutFwd = Fwd0.GetSafeNormal();
	OutRight = (RightLvl * Cr + UpLvl * (-Sr)).GetSafeNormal();
	OutUp = FVector::CrossProduct(OutFwd, OutRight).GetSafeNormal();
}

FRotator FFpvAcroQuadState::BasisToRPY(const FVector& Fwd, const FVector& Right, const FVector& Up)
{
	const float Horiz = FMath::Max(1e-5f, FMath::Sqrt(Fwd.X * Fwd.X + Fwd.Y * Fwd.Y));
	const float PitchDeg = FMath::RadiansToDegrees(FMath::Atan2(Fwd.Z, Horiz));
	const float YawDeg = FMath::RadiansToDegrees(FMath::Atan2(Fwd.Y, Fwd.X));
	const FVector RightLvl(-Fwd.Y / Horiz, Fwd.X / Horiz, 0.f);
	const FVector UpLvl = FVector::CrossProduct(Fwd, RightLvl);
	const float RollDeg = FMath::RadiansToDegrees(FMath::Atan2(-FVector::DotProduct(Right, UpLvl), FVector::DotProduct(Right, RightLvl)));
	return FRotator(PitchDeg, YawDeg, RollDeg);
}

void FFpvAcroQuadState::InitPose(const FVector& InPosCm, float YawDeg, float PitchDeg, float InitSpeedMps)
{
	PosCm = InPosCm;
	BasisFromRPY(0.f, PitchDeg, YawDeg, Fwd, Right, Up);
	const float Yr = FMath::DegreesToRadians(YawDeg);
	VelMps = FVector(FMath::Cos(Yr) * InitSpeedMps, FMath::Sin(Yr) * InitSpeedMps, 0.f);
	PitchDps = RollDps = YawDps = 0.f;
	FlightT = 0.f;
	LastThrottle = 0.46f;
	LastRollDeg = 0.f;
	LastPitchDeg = PitchDeg;
}

FRotator FFpvAcroQuadState::ToUE4Rotator()
{
	const FRotator R = BasisToRPY(Fwd, Right, Up);
	LastPitchDeg = R.Pitch;
	LastRollDeg = R.Roll;
	return R;
}

void FFpvAcroQuadState::GetCameraPose(FVector& OutCamPosCm, FRotator& OutCamRot, FVector& OutCamFwd, FVector& OutCamRight, FVector& OutCamUp) const
{
	const float TiltRad = FMath::DegreesToRadians(CamTiltDeg);
	OutCamFwd = RotAxis(Fwd, Right, -TiltRad).GetSafeNormal();
	OutCamUp = FVector::CrossProduct(OutCamFwd, Right).GetSafeNormal();
	OutCamRight = FVector::CrossProduct(OutCamUp, OutCamFwd).GetSafeNormal();
	OutCamPosCm = PosCm + Fwd * 18.f + Up * 5.f;
	OutCamRot = BasisToRPY(OutCamFwd, OutCamRight, OutCamUp);
}

void FFpvAcroQuadState::Step(float Dt, float Throttle, float PitchRate, float RollRate, float YawRate, float JamNorm)
{
	Dt = FMath::Clamp(Dt, 0.001f, 0.05f);
	FlightT += Dt;
	const float Thr = FMath::Clamp(Throttle, 0.05f, 1.f);
	LastThrottle = Thr;

	const float Jam = FMath::Clamp(JamNorm, 0.f, 1.f);
	if (Jam > 0.12f)
	{
		RollRate = FMath::Clamp(RollRate + Jam * 0.42f * FMath::Sin(FlightT * 9.5f), -1.f, 1.f);
		YawRate = FMath::Clamp(YawRate + Jam * 0.35f * FMath::Cos(FlightT * 7.2f), -1.f, 1.f);
	}

	const float Alpha = FMath::Clamp(Dt / FMath::Max(0.005f, RateTauS), 0.f, 1.f);
	PitchDps += (FMath::Clamp(PitchRate, -1.f, 1.f) * MaxPitchDps - PitchDps) * Alpha;
	RollDps += (FMath::Clamp(RollRate, -1.f, 1.f) * MaxRollDps - RollDps) * Alpha;
	YawDps += (FMath::Clamp(YawRate, -1.f, 1.f) * MaxYawDps - YawDps) * Alpha;

	const float Dp = FMath::DegreesToRadians(PitchDps * Dt);
	const float Dy = FMath::DegreesToRadians(YawDps * Dt);
	const float Dr = FMath::DegreesToRadians(RollDps * Dt);

	Fwd = RotAxis(Fwd, Right, -Dp);
	Up = RotAxis(Up, Right, -Dp);

	Fwd = RotAxis(Fwd, Up, Dy);
	Right = RotAxis(Right, Up, Dy);

	Right = RotAxis(Right, Fwd, -Dr);
	Up = RotAxis(Up, Fwd, -Dr);

	Fwd = Fwd.GetSafeNormal();
	Up = (Up - Fwd * FVector::DotProduct(Up, Fwd)).GetSafeNormal();
	Right = FVector::CrossProduct(Up, Fwd).GetSafeNormal();
	Up = FVector::CrossProduct(Fwd, Right).GetSafeNormal();

	const float ThrustA = Thr * MaxThrustAccel;
	const float Spd = VelMps.Size();
	const float DragK = LinearDrag + QuadDrag * Spd;
	const FVector Acc = Up * ThrustA - VelMps * DragK - FVector(0.f, 0.f, GravityMps2);
	VelMps += Acc * Dt;

	const float NewSpd = VelMps.Size();
	if (NewSpd > 42.f) VelMps *= (42.f / NewSpd);
	PosCm += VelMps * (Dt * 100.f);
}

bool FUe4ImuAcroGuidance::ProjectWorldToCam(const FVector& PtCm, const FVector& CamPosCm, const FVector& CamFwd, const FVector& CamRight, const FVector& CamUp, float VFovDeg, float Aspect, FVector2D& OutErr, float& OutDistM)
{
	const FVector Rel = PtCm - CamPosCm;
	const float Zf = FVector::DotProduct(Rel, CamFwd);
	if (Zf < 15.f) return false;
	const float TanHV = FMath::Tan(FMath::DegreesToRadians(0.5f * VFovDeg));
	const float TanHH = TanHV * Aspect;
	const float Xr = FVector::DotProduct(Rel, CamRight);
	const float Yu = FVector::DotProduct(Rel, CamUp);
	OutErr.X = (Xr / Zf) / FMath::Max(1e-4f, TanHH);
	OutErr.Y = -(Yu / Zf) / FMath::Max(1e-4f, TanHV);
	if (FMath::Abs(OutErr.X) > 1.35f || FMath::Abs(OutErr.Y) > 1.35f) return false;
	OutDistM = Rel.Size() * 0.01f;
	return true;
}

FVector FUe4ImuAcroGuidance::RayFromCamErr(float Ex, float Ey, const FVector& CamFwd, const FVector& CamRight, const FVector& CamUp, float VFovDeg, float Aspect)
{
	const float TanHV = FMath::Tan(FMath::DegreesToRadians(0.5f * VFovDeg));
	const float TanHH = TanHV * Aspect;
	return (CamFwd + CamRight * (Ex * TanHH) + CamUp * (-Ey * TanHV)).GetSafeNormal();
}

void FUe4ImuAcroGuidance::ComputeControls(const FFpvAcroQuadState& Quad, float Dt, const FVector& TargetWpCm, bool bHasOptErr, FVector2D OptErrXY, float CruiseMps, bool bTerminal, float& OutThrottle, float& OutPitchCmd, float& OutRollCmd, float& OutYawCmd)
{
	Dt = FMath::Max(0.005f, Dt);
	const float CurSpd = Quad.VelMps.Size();
	const FVector DragFF = Quad.VelMps * (Quad.LinearDrag + Quad.QuadDrag * CurSpd);
	FVector AimDir, ADes;
	if (bHasOptErr)
	{
		FVector CP, CF, CR, CU;
		FRotator CRot;
		Quad.GetCameraPose(CP, CRot, CF, CR, CU);
		const FVector ULos = RayFromCamErr(OptErrXY.X, OptErrXY.Y, CF, CR, CU, 78.f, 4.f / 3.f);
		FVector APn = FVector::ZeroVector;
		if (bHasPrevLos)
		{
			const FVector DLos = (ULos - PrevLos) / Dt;
			const FVector Omega = FVector::CrossProduct(ULos, DLos);
			const float Vc = FMath::Max(6.f, FVector::DotProduct(Quad.VelMps, ULos));
			APn = FVector::CrossProduct(Omega, ULos) * (3.8f * Vc);
		}
		PrevLos = ULos;
		bHasPrevLos = true;
		const float SpdT = CruiseMps;
		ADes = (ULos * SpdT - Quad.VelMps) * 3.1f + APn + DragFF;
		AimDir = ULos;
	}
	else
	{
		bHasPrevLos = false;
		const FVector DiffM = (TargetWpCm - Quad.PosCm) * 0.01f;
		const float DistM = FMath::Max(0.1f, DiffM.Size());
		const FVector UWp = DiffM / DistM;
		const float SpdT = bTerminal ? CruiseMps : (DistM < 14.f ? FMath::Min(CruiseMps, FMath::Max(11.f, DistM * 1.65f)) : CruiseMps);
		ADes = (UWp * SpdT - Quad.VelMps) * 2.6f + DragFF;
		AimDir = UWp;
	}

	const FVector FDes(ADes.X, ADes.Y, ADes.Z + Quad.GravityMps2);
	const float AzSafe = FMath::Max(2.f, FDes.Z);
	const float HNorm = FMath::Sqrt(FDes.X * FDes.X + FDes.Y * FDes.Y);
	const float MaxH = FMath::Max(AzSafe, Quad.GravityMps2) * FMath::Tan(FMath::DegreesToRadians(58.f));
	float AxS = FDes.X, AyS = FDes.Y;
	if (HNorm > MaxH && HNorm > 1e-6f)
	{
		const float Sc = MaxH / HNorm;
		AxS *= Sc;
		AyS *= Sc;
	}
	const float ThrustAcc = FMath::Sqrt(AxS * AxS + AyS * AyS + AzSafe * AzSafe);
	OutThrottle = FMath::Clamp(ThrustAcc / FMath::Max(1e-3f, Quad.MaxThrustAccel), 0.08f, 1.f);
	const FVector UpDes(AxS / FMath::Max(1e-5f, ThrustAcc), AyS / FMath::Max(1e-5f, ThrustAcc), AzSafe / FMath::Max(1e-5f, ThrustAcc));

	FVector HAim(AimDir.X, AimDir.Y, 0.f);
	if (HAim.Size2D() < 0.05f) HAim = FVector(Quad.Fwd.X, Quad.Fwd.Y, 0.f);
	const FVector HFwd = HAim.GetSafeNormal();
	const FVector RightDes = FVector::CrossProduct(UpDes, HFwd).GetSafeNormal();
	const FVector FwdDes = FVector::CrossProduct(RightDes, UpDes).GetSafeNormal();

	const FVector ERot = (FVector::CrossProduct(Quad.Fwd, FwdDes) + FVector::CrossProduct(Quad.Right, RightDes) + FVector::CrossProduct(Quad.Up, UpDes)) * 0.5f;
	const float DesP = FMath::RadiansToDegrees(-4.6f * FVector::DotProduct(ERot, Quad.Right)) - 0.08f * Quad.PitchDps;
	const float DesR = FMath::RadiansToDegrees(-4.6f * FVector::DotProduct(ERot, Quad.Fwd)) - 0.08f * Quad.RollDps;
	const float DesY = FMath::RadiansToDegrees(3.6f * FVector::DotProduct(ERot, Quad.Up)) - 0.08f * Quad.YawDps;
	OutPitchCmd = FMath::Clamp(DesP / Quad.MaxPitchDps, -1.f, 1.f);
	OutRollCmd = FMath::Clamp(DesR / Quad.MaxRollDps, -1.f, 1.f);
	OutYawCmd = FMath::Clamp(DesY / Quad.MaxYawDps, -1.f, 1.f);
}

void FP6FpvSwarmSystem::Init(APripyatP6CombatManager* InMgr)
{
	Mgr = InMgr;
	FString HunterPpoPath;
	HunterPolicy.LoadFromDisk(HunterPpoPath);
	LoadIndoorNavGraph();
	UWorld* W = Mgr ? Mgr->GetWorldSafe() : nullptr;
	if (!W) return;

	UStaticMesh* FpvSM = LoadObject<UStaticMesh>(nullptr, TEXT("/Game/Pripyat2009/DefenseKit/SM_Def_FPV_Kamikaze.SM_Def_FPV_Kamikaze"));
	UStaticMesh* SphereSM = LoadObject<UStaticMesh>(nullptr, TEXT("/Engine/BasicShapes/Sphere.Sphere"));
	UStaticMesh* BeaconSM = LoadObject<UStaticMesh>(nullptr, TEXT("/Game/Pripyat2009/DefenseKit/SM_Def_Tracer.SM_Def_Tracer"));
	UMaterialInterface* GlowRedMat = LoadObject<UMaterialInterface>(nullptr, TEXT("/Game/Pripyat2009/DefenseKit/M_Def_Glow_Red.M_Def_Glow_Red"));
	Mgr->KeepAssetAlive(FpvSM);
	Mgr->KeepAssetAlive(SphereSM);
	Mgr->KeepAssetAlive(BeaconSM);
	Mgr->KeepAssetAlive(GlowRedMat);
	FActorSpawnParameters Sp;
	Sp.SpawnCollisionHandlingOverride = ESpawnActorCollisionHandlingMethod::AlwaysSpawn;
	const FVector Park(0.f, 0.f, -15800.f);

	FpvDrone3DAttenuation = NewObject<USoundAttenuation>(Mgr, TEXT("FpvDrone3DAttenuation"));
	if (FpvDrone3DAttenuation)
	{
		FSoundAttenuationSettings& Att = FpvDrone3DAttenuation->Attenuation;
		Att.bAttenuate = true;
		Att.bSpatialize = true;
		Att.AttenuationShape = EAttenuationShape::Sphere;
		Att.AttenuationShapeExtents = FVector(1600.f, 0.f, 0.f);
		Att.FalloffDistance = 46000.f;
		Att.bAttenuateWithLPF = true;
		Att.LPFRadiusMin = 1800.f;
		Att.LPFRadiusMax = 44000.f;
		Att.LPFFrequencyAtMin = 20000.f;
		Att.LPFFrequencyAtMax = 2200.f;
		Mgr->KeepAssetAlive(FpvDrone3DAttenuation);
	}
	USoundBase* FpvLoopSnd = Mgr->FindSound(TEXT("fpv_terrifying_loop"));

	PoolFlightActors.Reset();
	PoolFlightAudioComps.Reset();
	if (FpvSM)
	{
		for (int32 i = 0; i < 12; ++i)
		{
			if (AStaticMeshActor* A = W->SpawnActor<AStaticMeshActor>(Park, FRotator::ZeroRotator, Sp))
			{
				A->SetMobility(EComponentMobility::Movable);
				if (UStaticMeshComponent* SMC = A->GetStaticMeshComponent())
				{
					SMC->SetMobility(EComponentMobility::Movable);
					SMC->SetStaticMesh(FpvSM);
					SMC->SetWorldScale3D(FVector(2.25f, 2.25f, 2.25f));
					SMC->SetCastShadow(false);
					SMC->SetCullDistance(220000.f);
					SMC->SetCollisionEnabled(ECollisionEnabled::NoCollision);
					UStaticMesh* UseBeaconSM = SphereSM ? SphereSM : BeaconSM;
					if (UseBeaconSM)
					{
						if (UStaticMeshComponent* BC = NewObject<UStaticMeshComponent>(A, TEXT("FpvRedBeacon")))
						{
							BC->RegisterComponent();
							BC->AttachToComponent(SMC, FAttachmentTransformRules::KeepRelativeTransform);
							BC->SetMobility(EComponentMobility::Movable);
							BC->SetStaticMesh(UseBeaconSM);
							if (GlowRedMat) BC->SetMaterial(0, GlowRedMat);
							BC->SetRelativeLocation(FVector(0.f, 0.f, 18.f));
							BC->SetRelativeScale3D(SphereSM ? FVector(0.42f, 0.42f, 0.42f) : FVector(0.55f, 1.25f, 1.25f));
							BC->SetCastShadow(false);
							BC->SetCollisionEnabled(ECollisionEnabled::NoCollision);
						}
					}
					UAudioComponent* AC = NewObject<UAudioComponent>(A, *FString::Printf(TEXT("FpvFlightAudio_%d"), i));
					if (AC)
					{
						AC->AttachToComponent(SMC, FAttachmentTransformRules::KeepRelativeTransform);
						AC->bAutoActivate = false;
						AC->bAutoDestroy = false;
						AC->bAllowSpatialization = true;
						AC->AttenuationSettings = FpvDrone3DAttenuation;
						AC->Priority = 1.6f;
						if (FpvLoopSnd) AC->SetSound(FpvLoopSnd);
						AC->RegisterComponent();
					}
					PoolFlightAudioComps.Add(AC);
				}
				else
				{
					PoolFlightAudioComps.Add(nullptr);
				}
				APripyatP6CombatManager::SetPoolActorVisible(A, false);
				PoolFlightActors.Add(A);
				Mgr->AddIgnoreActorForPlayerAndWorld(A);
			}
		}
	}
	FoliageIgnoreActors.Reset();
	for (TActorIterator<AActor> It(W); It; ++It)
	{
		AActor* Act = *It;
		if (!Act) continue;
		const FString ANm = Act->GetName();
		bool bFoliage = ANm.Contains(TEXT("Trees")) || ANm.Contains(TEXT("Grass"));
		if (!bFoliage)
		{
			if (UStaticMeshComponent* SMC = Act->FindComponentByClass<UStaticMeshComponent>())
			{
				if (UStaticMesh* SM = SMC->GetStaticMesh())
				{
					const FString MNm = SM->GetName();
					bFoliage = MNm.Contains(TEXT("Tree")) || MNm.Contains(TEXT("Bush")) || MNm.Contains(TEXT("Grass"));
				}
			}
		}
		if (bFoliage)
		{
			FoliageIgnoreActors.Add(Act);
		}
	}
	Reset();
}

void FP6FpvSwarmSystem::StopAllDroneAudio()
{
	for (const auto& ACPtr : PoolFlightAudioComps)
	{
		if (UAudioComponent* AC = ACPtr.Get())
		{
			if (AC->IsPlaying()) AC->Stop();
		}
	}
}

int32 FP6FpvSwarmSystem::GetActiveAudioVoiceCount() const
{
	int32 Cnt = 0;
	for (const auto& ACPtr : PoolFlightAudioComps)
	{
		if (const UAudioComponent* AC = ACPtr.Get())
		{
			if (AC->IsPlaying()) ++Cnt;
		}
	}
	return Cnt;
}

void FP6FpvSwarmSystem::Reset()
{
	StopAllDroneAudio();
	for (const auto& P : PoolFlightActors)
	{
		if (P.IsValid()) APripyatP6CombatManager::SetPoolActorVisible(P.Get(), false);
	}
	for (int32 i = 0; i < 12; ++i) SlotLoaded[i] = true;
	Ammo = 12;
	ReloadTimer = 0.f;
	ReloadSpeedMul = 1.f;
	LaunchCooldown = 0.f;
	DroneIdSeq = 0;
	Drones.Reset();
	GogglesDroneId = -1;
	StaticOutTimer = 0.f;
	bHaveGogglesInput = false;

	TotalLaunched = 0;
	TotalFpvKills = 0;
	TotalLostToAA = 0;
	TotalShotByPlayer = 0;
	TotalHuntersLaunched = 0;
	TotalHunterOutdoorSearches = 0;
	TotalHunterBuildingSearches = 0;
	TotalHunterIndoorEntries = 0;
	TotalHunterVisualLocks = 0;
	TotalHunterHitsOnPlayer = 0;
	TotalHunterLostToBotAA = 0;
	TotalHunterShotByPlayer = 0;
	TotalHunterStairTransitions = 0;
	TotalHunterRoomsChecked = 0;
}

void FP6FpvSwarmSystem::LoadIndoorNavGraph()
{
	IndoorTemplates.Reset();
	// Default blueprints calibrated from Pripyat P6 res_70 & res_93 geometry
	{
		FP6IndoorArchetypeTemplate T;
		T.NumStairwells = 2;
		T.StairwellXNorm = {-0.434f, 0.558f};
		T.LandingYNorm = 0.70f;
		T.InterLandingYNorm = -0.70f;
		T.DoorwayDxCm[0] = -265.f;
		T.DoorwayDxCm[1] = 265.f;
		T.RoomDepthDxCm[0] = -520.f;
		T.RoomDepthDxCm[1] = 520.f;
		T.DoorwayDyCm = 0.f;
		T.TypicalFloors = 9;
		IndoorTemplates.Add(TEXT("wide_building"), T);
	}
	{
		FP6IndoorArchetypeTemplate T;
		T.NumStairwells = 1;
		T.StairwellXNorm = {0.f};
		T.LandingYNorm = 0.286f;
		T.InterLandingYNorm = -0.184f;
		T.DoorwayDxCm[0] = -440.f;
		T.DoorwayDxCm[1] = 440.f;
		T.RoomDepthDxCm[0] = -700.f;
		T.RoomDepthDxCm[1] = 700.f;
		T.DoorwayDyCm = -145.f;
		T.TypicalFloors = 16;
		IndoorTemplates.Add(TEXT("highrise_9"), T);
	}
	{
		FP6IndoorArchetypeTemplate T;
		T.NumStairwells = 0;
		T.StairwellXNorm = {0.f};
		T.LandingYNorm = 0.f;
		T.InterLandingYNorm = 0.f;
		T.DoorwayDxCm[0] = -420.f;
		T.DoorwayDxCm[1] = 420.f;
		T.RoomDepthDxCm[0] = -750.f;
		T.RoomDepthDxCm[1] = 750.f;
		T.DoorwayDyCm = 0.f;
		T.TypicalFloors = 1;
		IndoorTemplates.Add(TEXT("key_building"), T);
	}

	const FString GraphPath = FP6NativeConfig::ResolveExternalOrBundledPath(TEXT("p6_indoor_nav_graph.json"));
	if (GraphPath.IsEmpty()) return;
	FString Raw;
	if (!FFileHelper::LoadFileToString(Raw, *GraphPath)) return;
	TSharedPtr<FJsonObject> Root;
	TSharedRef<TJsonReader<>> Reader = TJsonReaderFactory<>::Create(Raw);
	if (!FJsonSerializer::Deserialize(Reader, Root) || !Root.IsValid()) return;
	const TSharedPtr<FJsonObject>* ArchsObj = nullptr;
	if (!Root->TryGetObjectField(TEXT("archetypes"), ArchsObj) || !ArchsObj) return;

	for (const auto& Kv : (*ArchsObj)->Values)
	{
		const TSharedPtr<FJsonObject>* Obj = nullptr;
		if (!Kv.Value.IsValid() || !Kv.Value->TryGetObject(Obj) || !Obj) continue;
		FP6IndoorArchetypeTemplate T = IndoorTemplates.FindRef(Kv.Key);
		double V = 0.0;
		if ((*Obj)->TryGetNumberField(TEXT("num_stairwells"), V)) T.NumStairwells = static_cast<int32>(V);
		if ((*Obj)->TryGetNumberField(TEXT("landing_y_norm"), V)) T.LandingYNorm = static_cast<float>(V);
		if ((*Obj)->TryGetNumberField(TEXT("inter_landing_y_norm"), V)) T.InterLandingYNorm = static_cast<float>(V);
		if ((*Obj)->TryGetNumberField(TEXT("doorway_dy_cm"), V)) T.DoorwayDyCm = static_cast<float>(V);
		if ((*Obj)->TryGetNumberField(TEXT("typical_floors"), V)) T.TypicalFloors = static_cast<int32>(V);
		const TArray<TSharedPtr<FJsonValue>>* Arr = nullptr;
		if ((*Obj)->TryGetArrayField(TEXT("stairwell_x_norm"), Arr) && Arr && Arr->Num() > 0)
		{
			T.StairwellXNorm.Reset();
			for (const auto& X : *Arr) T.StairwellXNorm.Add(static_cast<float>(X->AsNumber()));
		}
		if ((*Obj)->TryGetArrayField(TEXT("doorway_dx_cm"), Arr) && Arr && Arr->Num() >= 2)
		{
			T.DoorwayDxCm[0] = static_cast<float>((*Arr)[0]->AsNumber());
			T.DoorwayDxCm[1] = static_cast<float>((*Arr)[1]->AsNumber());
		}
		if ((*Obj)->TryGetArrayField(TEXT("room_depth_dx_cm"), Arr) && Arr && Arr->Num() >= 2)
		{
			T.RoomDepthDxCm[0] = static_cast<float>((*Arr)[0]->AsNumber());
			T.RoomDepthDxCm[1] = static_cast<float>((*Arr)[1]->AsNumber());
		}
		IndoorTemplates.Add(Kv.Key, T);
	}
}

void FP6FpvSwarmSystem::ComputeHunterStairwellPoints(
	const FString& BKey, int32 SwIdx, int32 FloorIdx,
	FVector& OutEntrance, FVector& OutLanding, FVector& OutInter, FVector& OutRoomL, FVector& OutRoomR) const
{
	if (!Mgr) return;
	const FP6BuildingDesc* B = Mgr->GetScenario().Buildings.Find(BKey);
	if (!B) return;

	const FString BType = !B->bIsResidential ? TEXT("key_building") : ((B->NumWings <= 1) ? TEXT("highrise_9") : TEXT("wide_building"));
	const FP6IndoorArchetypeTemplate T = IndoorTemplates.FindRef(BType);
	const float Yr = FMath::DegreesToRadians(B->YawDeg);
	const float CosY = FMath::Cos(Yr), SinY = FMath::Sin(Yr);
	const float WorldDx = FMath::Max(500.f, B->BoxMax.X - B->BoxMin.X);
	const float WorldDy = FMath::Max(500.f, B->BoxMax.Y - B->BoxMin.Y);
	const bool bDiagWide = (BType == TEXT("wide_building") && FMath::Abs(SinY) > 0.25f && FMath::Abs(CosY) > 0.25f);
	const float Hx = (BType == TEXT("wide_building")) ? (bDiagWide ? 4332.f : FMath::Max(WorldDx, WorldDy) * 0.5f) : (WorldDx * 0.5f);
	const float Hy = (BType == TEXT("wide_building")) ? (bDiagWide ? 936.f : FMath::Min(WorldDx, WorldDy) * 0.5f) : (WorldDy * 0.5f);
	const float BaseZ = Mgr->FastGroundZ(B->CenterWorld.X, B->CenterWorld.Y);
	const float FloorPitchCm = (BType == TEXT("wide_building")) ? 320.f : 310.f;
	const float FloorZ = BaseZ + static_cast<float>(FMath::Max(1, FloorIdx) - 1) * FloorPitchCm + 185.f;

	auto ToWorld = [&](float Lx, float Ly, float Wz) -> FVector
	{
		return FVector(
			B->CenterWorld.X + Lx * CosY - Ly * SinY,
			B->CenterWorld.Y + Lx * SinY + Ly * CosY,
			Wz);
	};

	if (BType == TEXT("key_building"))
	{
		OutLanding = FVector(B->CenterWorld.X, B->CenterWorld.Y, BaseZ + 185.f);
		OutInter = OutLanding;
		OutEntrance = ToWorld(0.f, Hy + 220.f, BaseZ + 150.f);
		OutRoomL = ToWorld(-0.42f * Hx, 0.f, BaseZ + 185.f);
		OutRoomR = ToWorld(0.42f * Hx, 0.f, BaseZ + 185.f);
		return;
	}

	const int32 SwNum = FMath::Max(1, T.StairwellXNorm.Num());
	const float SxFrac = T.StairwellXNorm[FMath::Abs(SwIdx) % SwNum];
	const float Sx = SxFrac * Hx;
	const float LyLand = T.LandingYNorm * Hy;
	const float LyInter = T.InterLandingYNorm * Hy;
	const float EntY = (Hy + 210.f) * ((LyLand >= 0.f) ? 1.f : -1.f);

	OutLanding = ToWorld(Sx, LyLand, FloorZ);
	OutInter = ToWorld(Sx, LyInter, FloorZ + 0.5f * FloorPitchCm);
	OutEntrance = ToWorld(Sx, EntY, BaseZ + 150.f);
	OutRoomL = ToWorld(Sx + T.RoomDepthDxCm[0], LyLand + T.DoorwayDyCm, FloorZ);
	OutRoomR = ToWorld(Sx + T.RoomDepthDxCm[1], LyLand + T.DoorwayDyCm, FloorZ);
}

FString FP6FpvSwarmSystem::GetActiveHunterDecisionSummaryRu() const
{
	const FVector RefPt = Mgr ? Mgr->GetPlayerWorldLoc() : FVector::ZeroVector;
	float BestD2 = 1e18f;
	const FActiveFpvDrone* BestD = nullptr;
	for (const FActiveFpvDrone& D : Drones)
	{
		if (D.bIsPlayerHunter && !D.HunterLastDecisionRu.IsEmpty())
		{
			const float D2 = FVector::DistSquared(D.Quad.PosCm, RefPt);
			if (D2 < BestD2)
			{
				BestD2 = D2;
				BestD = &D;
			}
		}
	}
	if (BestD)
	{
		return FString::Printf(TEXT("#%d %s (Эт.%d)"), BestD->HunterSlot + 1, *BestD->HunterLastDecisionRu, BestD->HunterCurFloor);
	}
	return FString();
}

int32 FP6FpvSwarmSystem::LaunchPlayerHunters(const TArray<int32>& HunterSlots, const FVector& SearchOrigin, bool bDirectVisual)
{
	FP6MothershipSystem* MS = Mgr ? Mgr->GetMothershipSys() : nullptr;
	if (!MS || !MS->IsDeployed() || Ammo <= 0 || HunterSlots.Num() == 0 || PoolFlightActors.Num() == 0) return 0;

	int32 LaunchedNow = 0;
	const float MotherYaw = MS->GetBodyRot().Yaw;

	for (int32 Slot : HunterSlots)
	{
		if (Drones.Num() >= 10 || Ammo <= 0) break;
		int32 PickSlot = -1;
		for (int32 s = 0; s < 12; ++s)
		{
			if (SlotLoaded[s])
			{
				PickSlot = s;
				break;
			}
		}
		if (PickSlot < 0) break;

		int32 FreePoolIdx = -1;
		for (int32 p = 0; p < PoolFlightActors.Num(); ++p)
		{
			bool bBusy = false;
			for (const FActiveFpvDrone& Ex : Drones)
			{
				if (Ex.PoolIdx == p)
				{
					bBusy = true;
					break;
				}
			}
			if (!bBusy)
			{
				FreePoolIdx = p;
				break;
			}
		}
		if (FreePoolIdx < 0)
		{
			FreePoolIdx = FlightCursor % PoolFlightActors.Num();
			if (PoolFlightAudioComps.IsValidIndex(FreePoolIdx) && PoolFlightAudioComps[FreePoolIdx].IsValid())
			{
				PoolFlightAudioComps[FreePoolIdx]->Stop();
			}
		}
		++FlightCursor;
		AStaticMeshActor* FA = PoolFlightActors[FreePoolIdx].Get();
		if (!FA) continue;

		SlotLoaded[PickSlot] = false;
		--Ammo;
		MS->SetHardpointVisible(PickSlot, false);

		const FVector HpLoc = MS->GetHardpointWorldLoc(PickSlot);
		FActiveFpvDrone D;
		D.Id = ++DroneIdSeq;
		D.SlotIdx = PickSlot;
		D.PoolIdx = FreePoolIdx;
		D.BasePitch = 1.02f + static_cast<float>(Slot % 3) * 0.045f;
		D.Actor = FA;
		D.HP = Mgr ? FMath::Max(62.f, Mgr->GetConfig().FpvMaxHP * 2.4f) : 62.f;
		D.bPlayerLaunched = false;
		D.bIsPlayerHunter = true;
		D.HunterSlot = Slot;
		D.HunterPhase = EHunterFpvPhase::TransitToSector;
		D.AttackerRu = FString::Printf(TEXT("FPV-Охотник #%d"), Slot + 1);
		D.TargetUnitId = -2;
		D.bTargetPlayer = true;
		D.TargetCls = TEXT("PLAYER_SOLDIER");
		D.TargetLabelRu = TEXT("ИГРОК (ПОИСК ИИ)");
		D.SearchAnchorLoc = SearchOrigin;
		D.HunterOrbitAngleRad = FMath::DegreesToRadians(static_cast<float>(Slot) * 120.f);
		D.CruiseAglCm = 11500.f + static_cast<float>(Slot % 3) * 450.f;
		D.HunterActiveWp = SearchOrigin + FVector(0.f, 0.f, D.CruiseAglCm);
		D.TargetWorldLoc = SearchOrigin + FVector(0.f, 0.f, 110.f);
		if (bDirectVisual)
		{
			D.HunterSeekerTimer = 0.1f;
		}

		const float YawAim = FMath::RadiansToDegrees(FMath::Atan2(SearchOrigin.Y - HpLoc.Y, SearchOrigin.X - HpLoc.X));
		const float FanDeg = (static_cast<float>(Slot) - 1.0f) * 7.5f;
		const float InitYaw = FRotator::NormalizeAxis(MotherYaw + FMath::FindDeltaAngleDegrees(MotherYaw, YawAim) * 0.55f + FanDeg);
		D.Quad.InitPose(HpLoc, InitYaw, -8.f, 20.f);

		APripyatP6CombatManager::SetPoolActorVisible(FA, true);
		FA->SetActorLocationAndRotation(HpLoc, D.Quad.ToUE4Rotator());
		if (!IsEngineExitRequested() && PoolFlightAudioComps.IsValidIndex(D.PoolIdx))
		{
			if (UAudioComponent* AC = PoolFlightAudioComps[D.PoolIdx].Get())
			{
				AC->SetPitchMultiplier(D.BasePitch);
				AC->SetVolumeMultiplier(1.0f);
				AC->Play(FMath::FRandRange(0.f, 2.2f));
			}
		}
		Drones.Add(D);

		++LaunchedNow;
		++TotalLaunched;
		++TotalHuntersLaunched;
	}
	if (LaunchedNow > 0)
	{
		LaunchCooldown = 0.65f;
	}
	return LaunchedNow;
}

int32 FP6FpvSwarmSystem::LaunchSalvo(const TArray<FP6LockedTarget>& Targets, const FString& AttackerRu, bool bPlayerLaunched)
{
	FP6MothershipSystem* MS = Mgr ? Mgr->GetMothershipSys() : nullptr;
	if (!MS || !MS->IsDeployed() || Ammo <= 0 || Targets.Num() == 0 || PoolFlightActors.Num() == 0) return 0;

	int32 LaunchedNow = 0;
	const float MotherYaw = MS->GetBodyRot().Yaw;

	for (const FP6LockedTarget& T : Targets)
	{
		if (Drones.Num() >= 10 || Ammo <= 0) break;
		int32 PickSlot = -1;
		for (int32 s = 0; s < 12; ++s)
		{
			if (SlotLoaded[s])
			{
				PickSlot = s;
				break;
			}
		}
		if (PickSlot < 0) break;

		int32 FreePoolIdx = -1;
		for (int32 p = 0; p < PoolFlightActors.Num(); ++p)
		{
			bool bBusy = false;
			for (const FActiveFpvDrone& Ex : Drones)
			{
				if (Ex.PoolIdx == p)
				{
					bBusy = true;
					break;
				}
			}
			if (!bBusy)
			{
				FreePoolIdx = p;
				break;
			}
		}
		if (FreePoolIdx < 0)
		{
			FreePoolIdx = FlightCursor % PoolFlightActors.Num();
			if (PoolFlightAudioComps.IsValidIndex(FreePoolIdx) && PoolFlightAudioComps[FreePoolIdx].IsValid())
			{
				PoolFlightAudioComps[FreePoolIdx]->Stop();
			}
		}
		++FlightCursor;
		AStaticMeshActor* FA = PoolFlightActors[FreePoolIdx].Get();
		if (!FA) continue;

		SlotLoaded[PickSlot] = false;
		--Ammo;
		MS->SetHardpointVisible(PickSlot, false);

		const FVector HpLoc = MS->GetHardpointWorldLoc(PickSlot);
		FActiveFpvDrone D;
		D.Id = ++DroneIdSeq;
		D.SlotIdx = PickSlot;
		D.PoolIdx = FreePoolIdx;
		D.BasePitch = 0.95f + static_cast<float>(D.Id % 6) * 0.024f;
		D.Actor = FA;
		D.HP = Mgr ? FMath::Max(10.f, Mgr->GetConfig().FpvMaxHP) : 26.f;
		D.bPlayerLaunched = bPlayerLaunched;
		D.AttackerRu = AttackerRu;
		D.TargetUnitId = T.UnitId;
		D.bTargetPlayer = T.bIsPlayer;
		D.TargetCls = T.Cls;
		D.TargetLabelRu = T.LabelRu;
		D.TargetBKey = T.BKey;
		D.TargetSurface = T.Surface;
		D.TargetWinNorm = T.WinNorm;
		D.TargetWorldLoc = T.Loc;
		D.CruiseAglCm = 3800.f + static_cast<float>(PickSlot % 4) * 320.f;

		const float YawAim = FMath::RadiansToDegrees(FMath::Atan2(T.Loc.Y - HpLoc.Y, T.Loc.X - HpLoc.X));
		const float FanDeg = (static_cast<float>(LaunchedNow) - 2.0f) * 4.0f;
		const float InitYaw = FRotator::NormalizeAxis(MotherYaw + FMath::FindDeltaAngleDegrees(MotherYaw, YawAim) * 0.45f + FanDeg);
		D.Quad.InitPose(HpLoc, InitYaw, -8.f, 18.f);

		APripyatP6CombatManager::SetPoolActorVisible(FA, true);
		FA->SetActorLocationAndRotation(HpLoc, D.Quad.ToUE4Rotator());
		if (!IsEngineExitRequested() && PoolFlightAudioComps.IsValidIndex(D.PoolIdx))
		{
			if (UAudioComponent* AC = PoolFlightAudioComps[D.PoolIdx].Get())
			{
				AC->SetPitchMultiplier(D.BasePitch);
				AC->SetVolumeMultiplier(1.0f);
				AC->Play(FMath::FRandRange(0.f, 2.2f));
			}
		}
		Drones.Add(D);

		++LaunchedNow;
		++TotalLaunched;
	}
	if (LaunchedNow > 0)
	{
		LaunchCooldown = 0.85f;
	}
	return LaunchedNow;
}

bool FP6FpvSwarmSystem::EnterGoggles(bool bAllowAutoLaunch, EP6CameraMode ReturnMode)
{
	const bool bPausedCapture = (Mgr && Mgr->IsCaptureCombatPaused());
	FP6MothershipSystem* MS = Mgr ? Mgr->GetMothershipSys() : nullptr;

	FVector StartPos = (Mgr ? Mgr->GetPlayerWorldLoc() : FVector::ZeroVector) + FVector(0.f, 0.f, 220.f);
	FRotator StartRot = FRotator::ZeroRotator;
	if (bPausedCapture && ReturnMode == EP6CameraMode::ReconMothership && MS)
	{
		UWorld* W = Mgr->GetWorldSafe();
		const FVector MLoc = MS->GetWorldLoc();
		const FVector RayDir = FRotationMatrix(MS->GetGimbalRot()).GetScaledAxis(EAxis::X).GetSafeNormal();
		FCollisionQueryParams QP(SCENE_QUERY_STAT(P6PausedGogglesRay), false);
		QP.AddIgnoredActors(Mgr->GetWorldOnlyIgnoreActors());
		FHitResult Hit;
		if (W && W->LineTraceSingleByChannel(Hit, MLoc + RayDir * 120.f, MLoc + RayDir * 250000.f, ECC_Visibility, QP))
		{
			StartPos = Hit.ImpactPoint - RayDir * 520.f;
			StartPos.Z = FMath::Max(StartPos.Z, Mgr->FastGroundZ(StartPos.X, StartPos.Y) + 180.f);
			StartRot = RayDir.Rotation();
		}
		else
		{
			StartRot = FRotator(0.f, MS->GetGimbalRot().Yaw, 0.f);
		}
	}

	if (Drones.Num() == 0 && bAllowAutoLaunch)
	{
		if (bPausedCapture && Ammo <= 0)
		{
			SlotLoaded[0] = true;
			Ammo = 1;
		}
		if (MS && MS->IsDeployed())
		{
			MS->LaunchPlayerFpvSalvo(nullptr);
		}
		if (bPausedCapture && Drones.Num() == 0 && PoolFlightActors.Num() > 0)
		{
			if (AStaticMeshActor* FA = PoolFlightActors[0].Get())
			{
				FActiveFpvDrone D;
				D.Id = ++DroneIdSeq;
				D.SlotIdx = 0;
				D.PoolIdx = 0;
				D.BasePitch = 1.0f;
				D.Actor = FA;
				D.HP = 999.f;
				D.bPlayerLaunched = true;
				D.bManualAcro = true;
				D.AttackerRu = TEXT("ИГРОК (FPV)");
				D.TargetLabelRu = TEXT("Осмотр (пауза)");
				D.TargetWorldLoc = StartPos + StartRot.Vector() * 1500.f;
				D.Quad.InitPose(StartPos, StartRot.Yaw, FMath::Clamp(StartRot.Pitch, -45.f, 45.f), 0.f);
				Drones.Add(D);
			}
		}
	}
	if (Drones.Num() == 0)
	{
		Mgr->SetStatusBanner(TEXT("НЕТ АКТИВНЫХ FPV — СНАЧАЛА ЗАПУСТИТЕ РОЙ [K]!"), 2.2f);
		return false;
	}
	GogglesDroneId = Drones[0].Id;
	ReturnModeAfterGoggles = ReturnMode;
	StaticOutTimer = 0.f;
	if (bPausedCapture)
	{
		if (FActiveFpvDrone* GD = FindGogglesDrone())
		{
			GD->bManualAcro = true;
			GD->Quad.CamTiltDeg = 0.f;
			if (FVector::Dist(GD->Quad.PosCm, StartPos) > 18000.f)
			{
				GD->Quad.InitPose(StartPos, StartRot.Yaw, FMath::Clamp(StartRot.Pitch, -45.f, 45.f), 0.f);
				GD->Quad.VelMps = FVector::ZeroVector;
				if (GD->Actor.IsValid())
				{
					GD->Actor->SetActorLocationAndRotation(StartPos, GD->Quad.ToUE4Rotator());
				}
			}
			const FRotator R = GD->Quad.ToUE4Rotator();
			PausedExploreYawDeg = R.Yaw;
			PausedExplorePitchDeg = FMath::Clamp(R.Pitch, -80.f, 80.f);
			bPausedPoseInit = true;
		}
		Mgr->SetStatusBanner(TEXT("ОЧКИ FPV [3] НА ПАУЗЕ: ПВО отключено, дрон неуязвим • WASD+Пробел/Ctrl+Shift • [F8] Кадр"), 3.8f);
	}
	Mgr->PlaySound2DImmediate(TEXT("fpv_lock_beep"), 0.7f);
	return true;
}

void FP6FpvSwarmSystem::ExitGoggles(bool bPlayStatic)
{
	GogglesDroneId = -1;
	bHaveGogglesInput = false;
	bPausedPoseInit = false;
	if (bPlayStatic)
	{
		StaticOutTimer = 0.45f;
		Mgr->PlaySound2DImmediate(TEXT("fpv_static_burst"), 0.75f);
	}
}

void FP6FpvSwarmSystem::CycleGogglesTarget(int32 Dir)
{
	if (Drones.Num() <= 1) return;
	int32 CurIdx = 0;
	for (int32 i = 0; i < Drones.Num(); ++i)
	{
		if (Drones[i].Id == GogglesDroneId)
		{
			CurIdx = i;
			break;
		}
	}
	const int32 NextIdx = (CurIdx + Dir + Drones.Num()) % Drones.Num();
	GogglesDroneId = Drones[NextIdx].Id;
	Mgr->PlaySound2DImmediate(TEXT("fpv_lock_beep"), 0.6f);
}

FActiveFpvDrone* FP6FpvSwarmSystem::FindGogglesDrone()
{
	for (FActiveFpvDrone& D : Drones)
	{
		if (D.Id == GogglesDroneId) return &D;
	}
	return nullptr;
}

const FActiveFpvDrone* FP6FpvSwarmSystem::FindGogglesDrone() const
{
	for (const FActiveFpvDrone& D : Drones)
	{
		if (D.Id == GogglesDroneId) return &D;
	}
	return nullptr;
}

void FP6FpvSwarmSystem::ToggleManualAcro()
{
	if (FActiveFpvDrone* D = FindGogglesDrone())
	{
		D->bManualAcro = !D->bManualAcro;
		D->Guidance.ResetLos();
		Mgr->PlaySound2DImmediate(D->bManualAcro ? TEXT("fpv_manual_beep") : TEXT("fpv_lock_beep"), 0.75f);
		Mgr->SetStatusBanner(D->bManualAcro ? TEXT("FPV [F6]: РУЧНОЙ РЕЖИМ ACRO") : TEXT("FPV [F6]: АВТО-ДОВОДКА ИИ"), 2.2f);
	}
}

bool FP6FpvSwarmSystem::IsManualAcro() const
{
	const FActiveFpvDrone* D = FindGogglesDrone();
	return D ? D->bManualAcro : false;
}

void FP6FpvSwarmSystem::StepPausedGogglesInput(float FwdIn, float RightIn, float UpIn, bool bBoost, float MouseDx, float MouseDy)
{
	PausedFwd = FwdIn;
	PausedRight = RightIn;
	PausedUp = UpIn;
	bPausedBoost = bBoost;
	PausedMouseDx = MouseDx;
	PausedMouseDy = MouseDy;
}

void FP6FpvSwarmSystem::TickPausedGoggles(float Dt)
{
	FActiveFpvDrone* D = FindGogglesDrone();
	if (!D) return;
	if (StaticOutTimer > 0.f) StaticOutTimer = FMath::Max(0.f, StaticOutTimer - Dt);

	if (!bPausedPoseInit)
	{
		const FRotator R = D->Quad.ToUE4Rotator();
		PausedExploreYawDeg = R.Yaw;
		PausedExplorePitchDeg = FMath::Clamp(R.Pitch, -80.f, 80.f);
		bPausedPoseInit = true;
	}
	D->bManualAcro = true;
	D->Quad.CamTiltDeg = 0.f;
	D->RSSI = 1.0f;

	PausedExploreYawDeg += PausedMouseDx * 1.68f;
	PausedExplorePitchDeg = FMath::Clamp(PausedExplorePitchDeg + PausedMouseDy * 1.68f, -84.f, 84.f);

	const FRotator LookRot(PausedExplorePitchDeg, PausedExploreYawDeg, 0.f);
	const FVector FwdVec = LookRot.Vector();
	const FVector RightVec = FRotationMatrix(FRotator(0.f, PausedExploreYawDeg, 0.f)).GetScaledAxis(EAxis::Y);
	FVector MoveDir = FwdVec * PausedFwd + RightVec * PausedRight + FVector::UpVector * PausedUp;

	const float SpdCmS = bPausedBoost ? 1350.f : 560.f;
	FVector NewPos = D->Quad.PosCm;
	float MoveMps = 0.f;
	if (!MoveDir.IsNearlyZero())
	{
		MoveDir.Normalize();
		FVector Step = MoveDir * SpdCmS * Dt;
		if (!bPausedBoost && Mgr)
		{
			if (UWorld* W = Mgr->GetWorldSafe())
			{
				FCollisionQueryParams QP(SCENE_QUERY_STAT(P6PausedGogglesMove), false);
				QP.AddIgnoredActors(Mgr->GetWorldOnlyIgnoreActors());
				FHitResult Hit;
				if (W->SweepSingleByChannel(Hit, NewPos, NewPos + Step * 1.25f, FQuat::Identity, ECC_Visibility, FCollisionShape::MakeSphere(14.f), QP))
				{
					if (!Hit.bStartPenetrating && !Mgr->IsPointInBreach(Hit.ImpactPoint))
					{
						const float Proj = FVector::DotProduct(Step, Hit.ImpactNormal);
						if (Proj < 0.f) Step -= Hit.ImpactNormal * Proj;
					}
				}
			}
		}
		NewPos += Step;
		if (Mgr)
		{
			const float MinZ = Mgr->FastGroundZ(NewPos.X, NewPos.Y) - 110.f;
			if (NewPos.Z < MinZ) NewPos.Z = MinZ;
		}
		MoveMps = Step.Size() * 0.01f / FMath::Max(0.001f, Dt);
	}

	D->Quad.InitPose(NewPos, PausedExploreYawDeg, PausedExplorePitchDeg, 0.f);
	D->Quad.VelMps = MoveDir * MoveMps;
	D->Quad.LastRollDeg = 0.f;
	D->Quad.LastPitchDeg = PausedExplorePitchDeg;
	if (D->Actor.IsValid())
	{
		APripyatP6CombatManager::SetPoolActorVisible(D->Actor.Get(), false);
		D->Actor->SetActorLocationAndRotation(NewPos, D->Quad.ToUE4Rotator());
	}
	PausedMouseDx = 0.f;
	PausedMouseDy = 0.f;
}

void FP6FpvSwarmSystem::StepGogglesInput(float Dt, float FwdIn, float RightIn, float MouseDx, float MouseDy, bool bAutoLevelRmb)
{
	FActiveFpvDrone* D = FindGogglesDrone();
	if (!D || !D->bManualAcro)
	{
		bHaveGogglesInput = false;
		return;
	}
	bHaveGogglesInput = true;
	InThrottle = FMath::Clamp(0.56f + FwdIn * 0.42f, 0.14f, 1.0f);
	InYawCmd = FMath::Clamp(RightIn * 0.75f, -1.f, 1.f);
	InRollCmd = FMath::Clamp(MouseDx * 0.25f, -1.f, 1.f);
	InPitchCmd = FMath::Clamp(-MouseDy * 0.25f, -1.f, 1.f);
	if (bAutoLevelRmb)
	{
		InRollCmd = FMath::Clamp(-D->Quad.LastRollDeg * 0.045f, -1.f, 1.f);
		InPitchCmd = FMath::Clamp((-10.f - D->Quad.LastPitchDeg) * 0.045f, -1.f, 1.f);
	}
}

void FP6FpvSwarmSystem::RetargetOrAdvance(FActiveFpvDrone& D)
{
	if (!Mgr) return;
	if (D.bIsPlayerHunter)
	{
		return;
	}
	const FP6ScenarioData& Scen = Mgr->GetScenario();
	if (D.bTargetPlayer)
	{
		bool bCrouch = false;
		if (Mgr->IsPlayerAliveAndCrouching(bCrouch))
		{
			const FVector PLoc = Mgr->GetPlayerWorldLoc() + FVector(0.f, 0.f, bCrouch ? 65.f : 115.f);
			if (FVector::DistSquared(D.Quad.PosCm, PLoc) >= 450.f * 450.f)
			{
				D.TargetWorldLoc = PLoc;
			}
			return;
		}
		D.bTargetPlayer = false;
	}

	if (Scen.Units.IsValidIndex(D.TargetUnitId))
	{
		const FP6GarrisonUnit& U = Scen.Units[D.TargetUnitId];
		if (U.bAlive)
		{
			D.TargetWorldLoc = U.SpawnLoc + FVector(0.f, 0.f, 65.f);
			return;
		}
	}

	// Reassign to nearest alive non-Stugna defender
	float BestD2 = 1e18f;
	int32 BestIdx = -1;
	for (int32 i = 0; i < Scen.Units.Num(); ++i)
	{
		const FP6GarrisonUnit& U = Scen.Units[i];
		if (!U.bAlive || U.Cls == TEXT("stugna_p")) continue;
		const float D2 = FVector::DistSquared(D.Quad.PosCm, U.SpawnLoc);
		if (D2 < BestD2)
		{
			BestD2 = D2;
			BestIdx = i;
		}
	}
	if (BestIdx >= 0)
	{
		D.TargetUnitId = BestIdx;
		D.TargetCls = Scen.Units[BestIdx].Cls;
		D.TargetLabelRu = Scen.Units[BestIdx].LabelRu;
		D.TargetBKey = Scen.Units[BestIdx].BKey;
		D.TargetSurface = Scen.Units[BestIdx].Surface;
		D.TargetWinNorm = Scen.Units[BestIdx].WindowNormal2D;
		D.TargetWorldLoc = Scen.Units[BestIdx].SpawnLoc + FVector(0.f, 0.f, 65.f);
		D.bPassedWinApproach = false;
	}
}

void FP6FpvSwarmSystem::Tick(float Dt, bool bGogglesActive)
{
	if (StaticOutTimer > 0.f) StaticOutTimer = FMath::Max(0.f, StaticOutTimer - Dt);
	if (LaunchCooldown > 0.f) LaunchCooldown = FMath::Max(0.f, LaunchCooldown - Dt);

	// Reload 1 FPV per ReloadOneS (2.2x faster when Mothership >= 770 m stealth)
	if (Ammo < 12)
	{
		const float OneS = Mgr ? Mgr->GetConfig().FpvReloadOneS : 4.2f;
		ReloadTimer += Dt * ReloadSpeedMul;
		if (ReloadTimer >= OneS)
		{
			ReloadTimer -= OneS;
			for (int32 s = 0; s < 12; ++s)
			{
				if (!SlotLoaded[s])
				{
					SlotLoaded[s] = true;
					++Ammo;
					if (FP6MothershipSystem* MS = Mgr ? Mgr->GetMothershipSys() : nullptr)
					{
						MS->SetHardpointVisible(s, MS->IsDeployed());
					}
					break;
				}
			}
		}
	}
	else
	{
		ReloadTimer = 0.f;
	}

	UWorld* W = Mgr ? Mgr->GetWorldSafe() : nullptr;
	if (!W || Drones.Num() == 0) return;

	FCollisionQueryParams QP(SCENE_QUERY_STAT(P6FpvSweep), false);
	QP.AddIgnoredActors(Mgr->GetWorldOnlyIgnoreActors());
	for (const auto& WeakF : FoliageIgnoreActors)
	{
		if (WeakF.IsValid()) QP.AddIgnoredActor(WeakF.Get());
	}

	for (int32 i = Drones.Num() - 1; i >= 0; --i)
	{
		FActiveFpvDrone& D = Drones[i];
		D.Quad.CamTiltDeg = 20.f;
		D.Age += Dt;
		RetargetOrAdvance(D);

		const float MaxAgeS = D.bIsPlayerHunter ? 120.f : 75.f;
		if (D.Age > MaxAgeS)
		{
			DetonateDrone(D, D.Quad.PosCm, FVector(0.f, 0.f, 1.f), nullptr, nullptr);
			Drones.RemoveAt(i);
			continue;
		}

		FVector Wp = D.TargetWorldLoc;
		float CruiseMps = 31.5f;
		if (D.bIsPlayerHunter)
		{
			StepHunterDroneAI(D, Dt, W, QP, Wp, CruiseMps);
		}
		else
		{
			// Waypoint staging: high cruise above buildings/trees -> terminal dive
			const float Dist3Dm = FVector::Dist(D.Quad.PosCm, D.TargetWorldLoc) * 0.01f;
			const float Dist2Dm = FVector::Dist2D(D.Quad.PosCm, D.TargetWorldLoc) * 0.01f;
			if (!D.bTerminal && (Dist2Dm <= 58.f || Dist3Dm <= 66.f || D.Age >= 50.f))
			{
				D.bTerminal = true;
				if (!D.bDiveSfxPlayed)
				{
					D.bDiveSfxPlayed = true;
					Mgr->PlaySound3DImmediate(TEXT("fpv_dive_scream"), D.Quad.PosCm, 0.92f, D.BasePitch);
				}
			}

			if (!D.bTerminal)
			{
				const FVector Toward = (D.TargetWorldLoc - D.Quad.PosCm);
				const FVector StepXY = FVector(Toward.X, Toward.Y, 0.f).GetSafeNormal() * FMath::Min(Toward.Size2D(), 8500.f);
				const FVector CruiseXY = D.Quad.PosCm + StepXY;
				const float GroundAt = Mgr->FastGroundZ(CruiseXY.X, CruiseXY.Y);
				Wp = FVector(CruiseXY.X, CruiseXY.Y, FMath::Max(GroundAt + D.CruiseAglCm, D.TargetWorldLoc.Z + 1800.f));
			}
			else if (D.TargetSurface == TEXT("window") && !D.bPassedWinApproach)
			{
				const FVector WinApproach = D.TargetWorldLoc + FVector(D.TargetWinNorm.X, D.TargetWinNorm.Y, 0.f) * 1400.f + FVector(0.f, 0.f, 160.f);
				if (FVector::DistSquared(D.Quad.PosCm, WinApproach) < 650.f * 650.f || Dist2Dm < 18.f)
				{
					D.bPassedWinApproach = true;
				}
				else
				{
					Wp = WinApproach;
				}
			}
			if (D.bTerminal) CruiseMps = 37.5f;
		}

		// Optical 65% + 3D 35% terminal homing
		bool bHasOpt = false;
		FVector2D OptErr = FVector2D::ZeroVector;
		if (D.bTerminal && !D.bManualAcro && D.Age >= D.DetachDur)
		{
			FVector CP, CF, CR, CU;
			FRotator CRot;
			D.Quad.GetCameraPose(CP, CRot, CF, CR, CU);
			float UnusedDist = 0.f;
			if (FUe4ImuAcroGuidance::ProjectWorldToCam(Wp, CP, CF, CR, CU, 78.f, 4.f / 3.f, OptErr, UnusedDist))
			{
				const FVector RayOpt = FUe4ImuAcroGuidance::RayFromCamErr(OptErr.X, OptErr.Y, CF, CR, CU, 78.f, 4.f / 3.f);
				const FVector OptPt = CP + RayOpt * FVector::Dist(CP, Wp);
				Wp = Wp * 0.35f + OptPt * 0.65f;
				bHasOpt = true;
			}
		}

		float Thr = 0.52f, PCmd = 0.f, RCmd = 0.f, YCmd = 0.f;
		if (D.bManualAcro && D.Id == GogglesDroneId && bHaveGogglesInput)
		{
			Thr = InThrottle;
			PCmd = InPitchCmd;
			RCmd = InRollCmd;
			YCmd = InYawCmd;
		}
		else if (D.Age < D.DetachDur)
		{
			Thr = 0.28f;
			PCmd = -0.35f;
		}
		else
		{
			D.Guidance.ComputeControls(D.Quad, Dt, Wp, bHasOpt, OptErr, CruiseMps, D.bTerminal, Thr, PCmd, RCmd, YCmd);
		}

		const FVector PrevPos = D.Quad.PosCm;
		D.Quad.Step(Dt, Thr, PCmd, RCmd, YCmd, 0.f);
		const FVector NewPos = D.Quad.PosCm;

		if (D.Id == GogglesDroneId)
		{
			const float LinkD = FVector::Dist(NewPos, Mgr->GetMothershipSys() ? Mgr->GetMothershipSys()->GetWorldLoc() : NewPos) * 0.01f;
			D.RSSI = FMath::Clamp(1.0f - (LinkD / 2200.f) * 0.55f, 0.18f, 1.0f);
		}

		if (D.Actor.IsValid())
		{
			APripyatP6CombatManager::SetPoolActorVisible(D.Actor.Get(), !(bGogglesActive && D.Id == GogglesDroneId));
			D.Actor->SetActorLocationAndRotation(NewPos, D.Quad.ToUE4Rotator());
		}

		if (!IsEngineExitRequested() && PoolFlightAudioComps.IsValidIndex(D.PoolIdx))
		{
			if (UAudioComponent* AC = PoolFlightAudioComps[D.PoolIdx].Get())
			{
				const FVector CamLoc = Mgr->GetActiveCameraLoc();
				const FVector ToCam = CamLoc - NewPos;
				const float DistCm = ToCam.Size();
				if (DistCm > 52000.f)
				{
					if (AC->IsPlaying()) AC->Stop();
				}
				else
				{
					if (DistCm <= 50000.f && !AC->IsPlaying())
					{
						AC->Play(FMath::FRandRange(0.f, 2.2f));
					}
					const FVector ToCamDir = (DistCm > 1.f) ? (ToCam / DistCm) : FVector(1.f, 0.f, 0.f);
					const float VRadMps = FVector::DotProduct(D.Quad.VelMps, ToCamDir);
					const float Doppler = FMath::Clamp(343.f / FMath::Max(180.f, 343.f - VRadMps), 0.80f, 1.34f);
					const float SpdNorm = FMath::Clamp(D.Quad.SpeedMps() / 36.f, 0.f, 1.15f);
					const float RpmMul = 0.88f + 0.28f * D.Quad.LastThrottle + 0.16f * SpdNorm + (D.bTerminal ? 0.16f : 0.f);
					AC->SetPitchMultiplier(FMath::Clamp(D.BasePitch * RpmMul * Doppler, 0.78f, 1.75f));
					const bool bInThisGoggles = (bGogglesActive && D.Id == GogglesDroneId);
					AC->SetVolumeMultiplier(bInThisGoggles ? 0.58f : (D.bTerminal ? 1.15f : 0.98f));
				}
			}
		}

		D.TrailAcc += Dt;
		if (D.TrailAcc >= 0.14f && FVector::DistSquared(NewPos, Mgr->GetActiveCameraLoc()) <= 48000.f * 48000.f)
		{
			D.TrailAcc = 0.f;
			Mgr->SpawnAirSmokePuffPublic(NewPos - D.Quad.Fwd * 45.f, FVector(12.f, 8.f, 22.f), 0.95f, 2.45f, 1.15f);
		}

		// Proximity detonation <= 2.6 m (only when terminal/targeting, not while hunting through doorways) or swept collision hit
		FHitResult Hit;
		if (D.Age > 0.35f && W->LineTraceSingleByChannel(Hit, PrevPos, NewPos, ECC_Visibility, QP))
		{
			if (!Mgr->IsPointInBreach(Hit.ImpactPoint))
			{
				const bool bHunterSearching = D.bIsPlayerHunter &&
					(FVector::DistSquared(NewPos, Mgr->GetPlayerWorldLoc() + FVector(0.f, 0.f, 95.f)) > 320.f * 320.f);
				if (bHunterSearching)
				{
					if (D.bHunterIndoors)
					{
						D.Quad.PosCm = Hit.ImpactPoint + Hit.ImpactNormal * 18.f;
						D.Quad.VelMps -= Hit.ImpactNormal * FVector::DotProduct(D.Quad.VelMps, Hit.ImpactNormal) * 1.25f;
						D.Quad.VelMps *= 0.50f;
					}
					else
					{
						FVector N2D(Hit.ImpactNormal.X, Hit.ImpactNormal.Y, 0.f);
						if (!N2D.Normalize()) N2D = FVector(0.f, -1.f, 0.f);
						const FVector T1(-N2D.Y, N2D.X, 0.f);
						const FVector ToGoal2D = (D.HunterActiveWp - Hit.ImpactPoint).GetSafeNormal2D();
						const FVector SlideDir = (FVector::DotProduct(T1, ToGoal2D) >= 0.f) ? T1 : -T1;
						D.Quad.PosCm = Hit.ImpactPoint + Hit.ImpactNormal * 55.f + SlideDir * 85.f;
						D.Quad.VelMps = SlideDir * 18.5f + FVector(0.f, 0.f, 1.5f);
					}
					if (D.Actor.IsValid())
					{
						D.Actor->SetActorLocationAndRotation(D.Quad.PosCm, D.Quad.ToUE4Rotator());
					}
				}
				else
				{
					DetonateDrone(D, Hit.ImpactPoint, Hit.ImpactNormal, Hit.Component.Get(), Hit.GetActor());
					if (D.Id == GogglesDroneId) ExitGoggles(true);
					Drones.RemoveAt(i);
					continue;
				}
			}
		}

		const bool bCanProxDetonate = (!D.bIsPlayerHunter || D.HunterPhase == EHunterFpvPhase::TerminalAttack);
		const float ProxRadCm = D.bIsPlayerHunter ? 310.f : 260.f;
		if (bCanProxDetonate && FVector::DistSquared(NewPos, D.TargetWorldLoc) <= ProxRadCm * ProxRadCm)
		{
			DetonateDrone(D, D.TargetWorldLoc, FVector(0.f, 0.f, 1.f), nullptr, nullptr);
			if (D.Id == GogglesDroneId) ExitGoggles(true);
			Drones.RemoveAt(i);
			continue;
		}
	}
}

void FP6FpvSwarmSystem::DetonateDrone(FActiveFpvDrone& D, const FVector& HitLoc, const FVector& HitNorm, UPrimitiveComponent* HitComp, AActor* HitAct)
{
	if (PoolFlightAudioComps.IsValidIndex(D.PoolIdx) && PoolFlightAudioComps[D.PoolIdx].IsValid())
	{
		PoolFlightAudioComps[D.PoolIdx]->Stop();
	}
	if (D.Actor.IsValid()) APripyatP6CombatManager::SetPoolActorVisible(D.Actor.Get(), false);
	if (!Mgr) return;
	if (D.bIsPlayerHunter && FVector::Dist(HitLoc, Mgr->GetPlayerWorldLoc()) <= 850.f)
	{
		++TotalHunterHitsOnPlayer;
	}
	const FVector Dir = (HitLoc - D.Quad.PosCm).GetSafeNormal();
	Mgr->DetonateFpvWarhead(HitLoc, HitNorm, HitComp, HitAct, Dir, D.Id, D.AttackerRu);
}

bool FP6FpvSwarmSystem::CheckRayHit(const FVector& Start, const FVector& End, FVector& OutHitLoc, int32& OutDroneIdx) const
{
	for (int32 i = 0; i < Drones.Num(); ++i)
	{
		const FVector Closest = FMath::ClosestPointOnSegment(Drones[i].Quad.PosCm, Start, End);
		if (FVector::DistSquared(Closest, Drones[i].Quad.PosCm) <= 95.f * 95.f)
		{
			OutHitLoc = Closest;
			OutDroneIdx = i;
			return true;
		}
	}
	return false;
}

void FP6FpvSwarmSystem::ApplyDamageToDrone(int32 DroneIdx, float Dmg, bool bFromPlayer, const FString& AttackerRu, const FString& WeaponTag)
{
	if (!Drones.IsValidIndex(DroneIdx)) return;
	FActiveFpvDrone& D = Drones[DroneIdx];
	D.HP -= Dmg;
	if (D.HP > 0.f)
	{
		D.Quad.RollDps += (FMath::RandBool() ? 38.f : -38.f);
	}
	else
	{
		const FVector Loc = D.Quad.PosCm;
		if (PoolFlightAudioComps.IsValidIndex(D.PoolIdx) && PoolFlightAudioComps[D.PoolIdx].IsValid())
		{
			PoolFlightAudioComps[D.PoolIdx]->Stop();
		}
		if (D.Actor.IsValid()) APripyatP6CombatManager::SetPoolActorVisible(D.Actor.Get(), false);
		const int32 DeadId = D.Id;
		const bool bWasHunter = D.bIsPlayerHunter;
		const int32 DeadHunterSlot = D.HunterSlot;
		Drones.RemoveAt(DroneIdx);
		if (DeadId == GogglesDroneId) ExitGoggles(true);
		if (bFromPlayer)
		{
			++TotalShotByPlayer;
			if (bWasHunter) ++TotalHunterShotByPlayer;
		}
		else
		{
			++TotalLostToAA;
			if (bWasHunter) ++TotalHunterLostToBotAA;
		}

		if (Mgr)
		{
			Mgr->SpawnAirBurstVFX(Loc, 0.42f);
			const FString VictimName = bWasHunter
				? FString::Printf(TEXT("FPV-Охотник #%d"), DeadHunterSlot + 1)
				: FString::Printf(TEXT("FPV-Камикадзе #%d"), DeadId);
			Mgr->AddKillFeedExternal(AttackerRu, WeaponTag, TEXT("СБИТ"), VictimName, true, bWasHunter, false);
		}
	}
}

bool FP6FpvSwarmSystem::HasActiveDroneTargetingUnit(int32 UnitId) const
{
	for (const FActiveFpvDrone& D : Drones)
	{
		if (!D.bTargetPlayer && D.TargetUnitId == UnitId) return true;
	}
	return false;
}

bool FP6FpvSwarmSystem::HasThreatNearPoint(const FVector& Pt, float RadiusCm, float& OutNearestDistM) const
{
	float Best2 = RadiusCm * RadiusCm;
	bool bAny = false;
	for (const FActiveFpvDrone& D : Drones)
	{
		const float D2 = FVector::DistSquared(D.Quad.PosCm, Pt);
		if (D2 <= Best2)
		{
			Best2 = D2;
			bAny = true;
		}
	}
	OutNearestDistM = FMath::Sqrt(Best2) * 0.01f;
	return bAny;
}

void FP6FpvSwarmSystem::GetGogglesCameraPose(FVector& OutLoc, FRotator& OutRot, float& OutFovDeg) const
{
	if (const FActiveFpvDrone* D = FindGogglesDrone())
	{
		FVector CF, CR, CU;
		D->Quad.GetCameraPose(OutLoc, OutRot, CF, CR, CU);
		OutFovDeg = 100.f;
		return;
	}
	OutLoc = FVector::ZeroVector;
	OutRot = FRotator::ZeroRotator;
	OutFovDeg = 95.f;
}

FString FP6FpvSwarmSystem::GetGogglesHudLineRu() const
{
	if (const FActiveFpvDrone* D = FindGogglesDrone())
	{
		const FString ModeS = D->bManualAcro ? TEXT("РУЧНОЙ ACRO [F6]") : TEXT("АВТО-ДОВОДКА ИИ [F6]");
		return FString::Printf(TEXT("FPV #%d • %s • ЦЕЛЬ: %s"), D->Id, *ModeS, *D->TargetLabelRu);
	}
	return TEXT("ПОТЕРЯ СИГНАЛА 5.8 ГГц...");
}

float FP6FpvSwarmSystem::GetGogglesSpeedMps() const
{
	const FActiveFpvDrone* D = FindGogglesDrone();
	return D ? D->Quad.SpeedMps() : 0.f;
}

float FP6FpvSwarmSystem::GetGogglesRssi() const
{
	const FActiveFpvDrone* D = FindGogglesDrone();
	return D ? D->RSSI : 0.f;
}

void FP6FpvSwarmSystem::GetGogglesAttitudeDeg(float& OutPitch, float& OutRoll) const
{
	if (const FActiveFpvDrone* D = FindGogglesDrone())
	{
		OutPitch = D->Quad.LastPitchDeg;
		OutRoll = D->Quad.LastRollDeg;
		return;
	}
	OutPitch = OutRoll = 0.f;
}

FVector FP6FpvSwarmSystem::GetGogglesTargetScreenNorm() const
{
	const FActiveFpvDrone* D = FindGogglesDrone();
	if (!D) return FVector(0.5f, 0.5f, -1.f);
	FVector CP, CF, CR, CU;
	FRotator CRot;
	D->Quad.GetCameraPose(CP, CRot, CF, CR, CU);
	FVector2D Err;
	float DistM = 0.f;
	if (!FUe4ImuAcroGuidance::ProjectWorldToCam(D->TargetWorldLoc, CP, CF, CR, CU, 78.f, 4.f / 3.f, Err, DistM))
	{
		return FVector(0.5f, 0.5f, -1.f);
	}
	return FVector(0.5f + 0.5f * Err.X, 0.5f + 0.5f * Err.Y, DistM);
}

int32 FP6FpvSwarmSystem::GetActivePlayerHunterCount() const
{
	int32 Cnt = 0;
	for (const FActiveFpvDrone& D : Drones)
	{
		if (D.bIsPlayerHunter) ++Cnt;
	}
	return Cnt;
}

void FP6FpvSwarmSystem::GetMissingPlayerHunterSlots(int32 Quota, TArray<int32>& OutMissingSlots) const
{
	OutMissingSlots.Reset();
	for (int32 Slot = 0; Slot < Quota; ++Slot)
	{
		bool bHave = false;
		for (const FActiveFpvDrone& D : Drones)
		{
			if (D.bIsPlayerHunter && D.HunterSlot == Slot)
			{
				bHave = true;
				break;
			}
		}
		if (!bHave) OutMissingSlots.Add(Slot);
	}
}

bool FP6FpvSwarmSystem::GetNearestPlayerHunterStatus(const FVector& PlayerLoc, float& OutNearestDistM, FString& OutPhaseRu) const
{
	float BestD2 = 1e18f;
	const FActiveFpvDrone* BestD = nullptr;
	for (const FActiveFpvDrone& D : Drones)
	{
		if (!D.bIsPlayerHunter) continue;
		const float D2 = FVector::DistSquared(D.Quad.PosCm, PlayerLoc);
		if (D2 < BestD2)
		{
			BestD2 = D2;
			BestD = &D;
		}
	}
	if (!BestD)
	{
		OutNearestDistM = 999.f;
		OutPhaseRu.Reset();
		return false;
	}
	OutNearestDistM = FMath::Sqrt(BestD2) * 0.01f;
	switch (BestD->HunterPhase)
	{
	case EHunterFpvPhase::TerminalAttack: OutPhaseRu = TEXT("ПИКИРУЕТ НА ВАС!"); break;
	case EHunterFpvPhase::PortalEntry: OutPhaseRu = TEXT("ВЛЕТАЕТ В ОКНО/ДОМ!"); break;
	case EHunterFpvPhase::BuildingSearch: OutPhaseRu = TEXT("ПОИСК В ДОМАХ"); break;
	case EHunterFpvPhase::OutdoorSearch: OutPhaseRu = TEXT("ПОИСК НА УЛИЦЕ"); break;
	default: OutPhaseRu = TEXT("ПОДЛЁТ К РАЙОНУ"); break;
	}
	return true;
}

void FP6FpvSwarmSystem::ClearWaveHuntersAndRefillForTest()
{
	StopAllDroneAudio();
	for (const auto& P : PoolFlightActors)
	{
		if (P.IsValid()) APripyatP6CombatManager::SetPoolActorVisible(P.Get(), false);
	}
	Drones.Reset();
	if (GogglesDroneId >= 0) ExitGoggles(false);
	for (int32 i = 0; i < 12; ++i) SlotLoaded[i] = true;
	Ammo = 12;
	LaunchCooldown = 0.f;
	ReloadTimer = 0.f;
	if (FP6MothershipSystem* MS = Mgr ? Mgr->GetMothershipSys() : nullptr)
	{
		for (int32 s = 0; s < 12; ++s) MS->SetHardpointVisible(s, MS->IsDeployed());
	}
}

void FP6FpvSwarmSystem::SharePlayerFixAcrossHunters(const FVector& ConfirmedPlayerLoc)
{
	for (FActiveFpvDrone& D : Drones)
	{
		if (!D.bIsPlayerHunter || D.HunterPhase == EHunterFpvPhase::TerminalAttack) continue;
		D.SearchAnchorLoc = ConfirmedPlayerLoc;
		D.bHunterCheckedOutdoorAnchor = false;
		D.HunterOutdoorAnchorDwellT = 0.f;
		if (!D.bHunterIndoors && Mgr)
		{
			const FString NewBK = Mgr->FindNearestBuildingKey(ConfirmedPlayerLoc, 8500.f);
			if (!NewBK.IsEmpty() && NewBK != D.HunterSearchBKey)
			{
				D.HunterSearchBKey = NewBK;
				D.HunterGoalFloor = 0;
				D.HunterRoomsMask = 0;
				D.HunterVisitedFloorsMask = 0;
				D.HunterVisitedSwMask = 0;
				D.HunterStairStage = 0;
			}
		}
	}
}

void FP6FpvSwarmSystem::StepHunterDroneAI(FActiveFpvDrone& D, float Dt, UWorld* W, const FCollisionQueryParams& QP, FVector& OutWp, float& OutCruiseMps)
{
	D.HunterPhaseTime += Dt;
	D.HunterSeekerTimer += Dt;
	D.HunterPpoTimer += Dt;
	D.HunterLastSeenAgeS += Dt;

	auto HasClearRayIgnoringBreach = [&](const FVector& A, const FVector& B) -> bool
	{
		if (!W) return true;
		FVector CurA = A;
		const FVector Dir = (B - A).GetSafeNormal();
		for (int32 Hop = 0; Hop < 4; ++Hop)
		{
			FHitResult Hit;
			if (!W->LineTraceSingleByChannel(Hit, CurA, B, ECC_Visibility, QP))
			{
				return true;
			}
			if (Mgr && Mgr->IsPointInBreach(Hit.ImpactPoint))
			{
				CurA = Hit.ImpactPoint + Dir * 110.f;
				if (FVector::DotProduct(B - CurA, Dir) <= 20.f) return true;
				continue;
			}
			return false;
		}
		return false;
	};

	FP6MothershipSystem* MS = Mgr ? Mgr->GetMothershipSys() : nullptr;
	const bool bMsSeesPlayer = (MS && MS->IsPlayerInSightNow());
	if (bMsSeesPlayer)
	{
		D.SearchAnchorLoc = MS->GetLastKnownPlayerLoc();
		D.HunterLastSeenAgeS = 0.f;
	}

	// 1) Onboard optical + close indoor seeker (~5-8 Hz)
	bool bPlayerAlive = false;
	bool bCrouch = false;
	FVector PlayerEye = Mgr ? (Mgr->GetPlayerWorldLoc() + FVector(0.f, 0.f, 115.f)) : FVector::ZeroVector;
	if (Mgr && Mgr->IsPlayerAliveAndCrouching(bCrouch))
	{
		bPlayerAlive = true;
		PlayerEye = Mgr->GetPlayerWorldLoc() + FVector(0.f, 0.f, bCrouch ? 75.f : 125.f);
	}

	const bool bVeryCloseToPlayer = bPlayerAlive && (FVector::DistSquared(D.Quad.PosCm, PlayerEye) <= 2400.f * 2400.f);
	if (!bPlayerAlive)
	{
		D.bHunterHasVisualLock = false;
	}
	else if (D.HunterSeekerTimer >= 0.12f || bVeryCloseToPlayer)
	{
		D.HunterSeekerTimer = 0.f;
		const float DistCm = FVector::Dist(D.Quad.PosCm, PlayerEye);
		const FVector ToP = (PlayerEye - D.Quad.PosCm).GetSafeNormal();
		const float CosFwd = FVector::DotProduct(D.Quad.Fwd, ToP);
		const bool bInsideSameRoom = D.bHunterIndoors && (FVector::Dist2D(D.Quad.PosCm, PlayerEye) <= 380.f) && (FMath::Abs(D.Quad.PosCm.Z - PlayerEye.Z) <= 185.f);
		const bool bHasLOS = HasClearRayIgnoringBreach(D.Quad.PosCm, PlayerEye);
		if (!D.bHunterIndoors && DistCm <= 14500.f && bHasLOS)
		{
			D.HunterLastSeenAgeS = 0.f;
			D.SearchAnchorLoc = Mgr->GetPlayerWorldLoc();
			SharePlayerFixAcrossHunters(D.SearchAnchorLoc);
		}
		const bool bIndoorLock = D.bHunterIndoors && (FMath::Abs(D.Quad.PosCm.Z - PlayerEye.Z) <= 215.f) &&
			(bInsideSameRoom || (DistCm <= 1850.f && bHasLOS));
		const bool bOutdoorLock = !D.bHunterIndoors && (D.Quad.PosCm.Y >= 11800.f) &&
			((DistCm <= 5200.f && CosFwd >= -0.25f) || DistCm <= 2600.f) && bHasLOS;
		if (bIndoorLock || bOutdoorLock)
		{
			if (!D.bHunterHasVisualLock)
			{
				D.HunterPpoTimer = 0.5f;
			}
			D.bHunterHasVisualLock = true;
			D.HunterLastSeenAgeS = 0.f;
			D.TargetWorldLoc = PlayerEye;
			D.SearchAnchorLoc = Mgr->GetPlayerWorldLoc();
			SharePlayerFixAcrossHunters(D.SearchAnchorLoc);
			if (!D.bHunterCountedVisualLock)
			{
				D.bHunterCountedVisualLock = true;
				++TotalHunterVisualLocks;
			}
			if (!D.bDiveSfxPlayed && Mgr)
			{
				D.bDiveSfxPlayed = true;
				Mgr->PlaySound3DImmediate(TEXT("fpv_dive_scream"), D.Quad.PosCm, 0.96f, D.BasePitch);
			}
		}
		else if (D.bHunterHasVisualLock && ((D.bHunterIndoors && FMath::Abs(D.Quad.PosCm.Z - PlayerEye.Z) > 245.f) || (!bHasLOS && DistCm > 2600.f)))
		{
			D.bHunterHasVisualLock = false;
			D.bTerminal = false;
			D.HunterPhase = D.bHunterIndoors ? EHunterFpvPhase::PortalEntry : EHunterFpvPhase::OutdoorSearch;
			D.HunterPpoTimer = 0.5f;
		}
	}
	const bool bHasVisualLock = D.bHunterHasVisualLock;

	// Resolve target building archetype & stairwell structure
	FString CandBK = D.HunterSearchBKey;
	if (CandBK.IsEmpty() && Mgr)
	{
		CandBK = Mgr->FindNearestBuildingKey(D.SearchAnchorLoc, 8500.f);
		if (!CandBK.IsEmpty())
		{
			D.HunterSearchBKey = CandBK;
		}
	}
	const FP6BuildingDesc* BDesc = (Mgr && !CandBK.IsEmpty()) ? Mgr->GetScenario().Buildings.Find(CandBK) : nullptr;
	FString BType = TEXT("street");
	float BBaseZ = Mgr ? Mgr->FastGroundZ(D.SearchAnchorLoc.X, D.SearchAnchorLoc.Y) : 0.f;
	float FloorPitchCm = 310.f;
	if (BDesc)
	{
		BType = !BDesc->bIsResidential ? TEXT("key_building") : ((BDesc->NumWings <= 1) ? TEXT("highrise_9") : TEXT("wide_building"));
		FloorPitchCm = (BType == TEXT("wide_building")) ? 320.f : 310.f;
		BBaseZ = Mgr ? Mgr->FastGroundZ(BDesc->CenterWorld.X, BDesc->CenterWorld.Y) : BDesc->CenterWorld.Z;
		D.HunterMaxFloors = (BType == TEXT("key_building")) ? 1 : FMath::Clamp(FMath::RoundToInt((BDesc->RoofZWorld - BBaseZ) / FloorPitchCm), 2, 16);
		D.HunterNumStairwells = (BType == TEXT("wide_building")) ? 2 : 1;
	}
	const int32 EstTargetFloor = (BType == TEXT("key_building") || !BDesc)
		? 1
		: FMath::Clamp(1 + FMath::RoundToInt((D.SearchAnchorLoc.Z - (BBaseZ + 95.f)) / FloorPitchCm), 1, D.HunterMaxFloors);

	if (!D.bHunterIndoors && D.HunterNumStairwells > 1 && BDesc)
	{
		FVector E0, E1, Dummy;
		ComputeHunterStairwellPoints(CandBK, 0, 1, E0, Dummy, Dummy, Dummy, Dummy);
		ComputeHunterStairwellPoints(CandBK, 1, 1, E1, Dummy, Dummy, Dummy, Dummy);
		D.HunterStairwellIdx = (FVector::DistSquared(D.SearchAnchorLoc, E0) <= FVector::DistSquared(D.SearchAnchorLoc, E1)) ? 0 : 1;
	}
	if (D.HunterGoalFloor <= 0)
	{
		D.HunterGoalFloor = EstTargetFloor;
	}
	D.HunterGoalFloor = FMath::Clamp(D.HunterGoalFloor, 1, FMath::Max(1, D.HunterMaxFloors));

	const int32 SwFloorBitOffset = (D.HunterStairwellIdx % 2) * 16;
	const uint32 RBit0 = 1u << (SwFloorBitOffset + FMath::Clamp(D.HunterCurFloor - 1, 0, 7) * 2);
	const uint32 RBit1 = 1u << (SwFloorBitOffset + FMath::Clamp(D.HunterCurFloor - 1, 0, 7) * 2 + 1);
	const int32 DoneRoomsOnFloor = ((D.HunterRoomsMask & RBit0) ? 1 : 0) + ((D.HunterRoomsMask & RBit1) ? 1 : 0);

	const int32 GFClamped = FMath::Clamp(D.HunterGoalFloor - 1, 0, 7);
	const uint32 GRBit0 = 1u << (SwFloorBitOffset + GFClamped * 2);
	const uint32 GRBit1 = 1u << (SwFloorBitOffset + GFClamped * 2 + 1);
	if (D.bHunterIndoors && !bHasVisualLock && (D.HunterRoomsMask & GRBit0) && (D.HunterRoomsMask & GRBit1))
	{
		for (int32 d = 1; d <= D.HunterMaxFloors; ++d)
		{
			const int32 FDown = D.HunterCurFloor - d;
			if (FDown >= 1 && FDown <= 8)
			{
				const uint32 B0 = 1u << (SwFloorBitOffset + (FDown - 1) * 2);
				const uint32 B1 = 1u << (SwFloorBitOffset + (FDown - 1) * 2 + 1);
				if (!((D.HunterRoomsMask & B0) && (D.HunterRoomsMask & B1)))
				{
					D.HunterGoalFloor = FDown;
					break;
				}
			}
			const int32 FUp = D.HunterCurFloor + d;
			if (FUp <= FMath::Min(D.HunterMaxFloors, 8))
			{
				const uint32 B0 = 1u << (SwFloorBitOffset + (FUp - 1) * 2);
				const uint32 B1 = 1u << (SwFloorBitOffset + (FUp - 1) * 2 + 1);
				if (!((D.HunterRoomsMask & B0) && (D.HunterRoomsMask & B1)))
				{
					D.HunterGoalFloor = FUp;
					break;
				}
			}
		}
	}

	FVector Ent1Pt = D.SearchAnchorLoc, Land1Pt = D.SearchAnchorLoc, Dummy1;
	FVector EntCur = D.SearchAnchorLoc, LandCur = D.SearchAnchorLoc, InterCur = D.SearchAnchorLoc, RoomLPt = D.SearchAnchorLoc, RoomRPt = D.SearchAnchorLoc;
	if (!CandBK.IsEmpty())
	{
		ComputeHunterStairwellPoints(CandBK, D.HunterStairwellIdx, 1, Ent1Pt, Land1Pt, Dummy1, Dummy1, Dummy1);
		ComputeHunterStairwellPoints(CandBK, D.HunterStairwellIdx, D.HunterCurFloor, EntCur, LandCur, InterCur, RoomLPt, RoomRPt);
	}
	bool bAnchorInsideBldg = false;
	if (BDesc)
	{
		const float YrA = FMath::DegreesToRadians(BDesc->YawDeg);
		const float CosA = FMath::Cos(YrA), SinA = FMath::Sin(YrA);
		const bool bDiagA = (BDesc->bIsResidential && BDesc->NumWings > 1 && FMath::Abs(SinA) > 0.25f && FMath::Abs(CosA) > 0.25f);
		const float HxA = bDiagA ? (4332.f * FMath::Max(BDesc->ScaleXYZ.X, 0.5f)) : ((BDesc->BoxMax.X - BDesc->BoxMin.X) * 0.5f);
		const float HyA = bDiagA ? (936.f * FMath::Max(BDesc->ScaleXYZ.Y, 0.5f)) : ((BDesc->BoxMax.Y - BDesc->BoxMin.Y) * 0.5f);
		const float UseCos = bDiagA ? CosA : 1.f;
		const float UseSin = bDiagA ? SinA : 0.f;
		const float DxA = D.SearchAnchorLoc.X - BDesc->CenterWorld.X;
		const float DyA = D.SearchAnchorLoc.Y - BDesc->CenterWorld.Y;
		const float LocXA = DxA * UseCos + DyA * UseSin;
		const float LocYA = -DxA * UseSin + DyA * UseCos;
		bAnchorInsideBldg = (FMath::Abs(LocXA) <= HxA + 90.f && FMath::Abs(LocYA) <= HyA + 90.f);
	}
	if (!D.bHunterIndoors && !bAnchorInsideBldg && !D.bHunterCheckedOutdoorAnchor)
	{
		const float AnchorGz = Mgr ? Mgr->FastGroundZ(D.SearchAnchorLoc.X, D.SearchAnchorLoc.Y) : D.SearchAnchorLoc.Z;
		Ent1Pt = FVector(D.SearchAnchorLoc.X, D.SearchAnchorLoc.Y, AnchorGz + 135.f);
		if (FVector::Dist2D(D.Quad.PosCm, D.SearchAnchorLoc) <= 1500.f && !bHasVisualLock)
		{
			D.HunterOutdoorAnchorDwellT += Dt;
			if (D.HunterOutdoorAnchorDwellT >= 2.5f)
			{
				D.bHunterCheckedOutdoorAnchor = true;
				D.HunterPpoTimer = 0.5f;
			}
		}
	}
	const float BldgApproachDist2DM = (!D.bHunterIndoors ? FVector::Dist2D(Ent1Pt, D.Quad.PosCm) : FVector::Dist2D(D.SearchAnchorLoc, D.Quad.PosCm)) * 0.01f;
	const float GoalZCm = !D.bHunterIndoors ? Ent1Pt.Z : (BBaseZ + static_cast<float>(D.HunterGoalFloor - 1) * FloorPitchCm + 185.f);
	const float DzM = (GoalZCm - D.Quad.PosCm.Z) * 0.01f;

	// 2) Compute real 22-dim observation & run native HunterPPO every 0.5 s (NO hardcoded action overrides)
	if (D.HunterPpoTimer >= 0.5f && Mgr)
	{
		D.HunterPpoTimer = 0.f;

		// Real 3D AA exposure behind building hulls (max 6 traces per 0.5s check -> 0 FPS impact)
		float AAExp = 0.f;
		if (!D.bHunterIndoors && W)
		{
			const auto& Units = Mgr->GetScenario().Units;
			float ExpRaw = 0.f;
			int32 Traces = 0;
			for (const FP6GarrisonUnit& U : Units)
			{
				if (!U.bAlive || U.Cls == TEXT("stugna_p")) continue;
				const bool bIsAA = (U.Cls == TEXT("aa_system") || U.Cls == TEXT("pickup_aa") || U.Cls == TEXT("minigun"));
				const float MaxRngCm = bIsAA ? 46000.f : 29000.f;
				if (FVector::DistSquared(U.SpawnLoc, D.Quad.PosCm) <= MaxRngCm * MaxRngCm)
				{
					FHitResult AaHit;
					if (!W->LineTraceSingleByChannel(AaHit, U.SpawnLoc + FVector(0.f, 0.f, 140.f), D.Quad.PosCm, ECC_Visibility, QP))
					{
						ExpRaw += bIsAA ? 1.0f : 0.45f;
					}
					if (++Traces >= 6 || ExpRaw >= 6.0f) break;
				}
			}
			AAExp = FMath::Clamp(ExpRaw / 6.0f, 0.f, 1.f);
		}
		D.HunterCachedAAExp = AAExp;

		// Nearest cover building distance
		float NearestBldgM = 120.f;
		for (const auto& Kv : Mgr->GetScenario().Buildings)
		{
			const float DM = FMath::Max(0.f, (FVector::Dist2D(D.Quad.PosCm, Kv.Value.CenterWorld) - 1800.f) * 0.01f);
			if (DM < NearestBldgM) NearestBldgM = DM;
		}

		const float BTypeNum = (BType == TEXT("wide_building")) ? 1.0f : ((BType == TEXT("highrise_9")) ? 0.67f : ((BType == TEXT("key_building")) ? 0.33f : 0.f));

		int32 VisitedFloorsCnt = 0;
		for (int32 f = 0; f < 16; ++f)
		{
			if (D.HunterVisitedFloorsMask & (1u << (SwFloorBitOffset + f))) ++VisitedFloorsCnt;
		}
		const uint8 OtherSwBit = static_cast<uint8>(1u << ((1 - (D.HunterStairwellIdx % 2))));

		TArray<float> Obs;
		Obs.SetNumZeroed(22);
		Obs[0] = FMath::Clamp(BldgApproachDist2DM / 600.f, 0.f, 1.5f);
		Obs[1] = FMath::Clamp(DzM / 36.f, -1.5f, 1.5f);
		Obs[2] = FMath::Clamp(D.HunterLastSeenAgeS / 30.f, 0.f, 1.5f);
		Obs[3] = bMsSeesPlayer ? 1.0f : 0.f;
		Obs[4] = bHasVisualLock ? 1.0f : 0.f;
		Obs[5] = AAExp;
		Obs[6] = FMath::Clamp(NearestBldgM / 120.f, 0.f, 1.5f);
		Obs[7] = BTypeNum;
		Obs[8] = D.bHunterIndoors ? 1.0f : 0.f;
		Obs[9] = FMath::Clamp(static_cast<float>(D.HunterCurFloor) / 12.f, 0.f, 1.2f);
		Obs[10] = FMath::Clamp(static_cast<float>(D.HunterGoalFloor - D.HunterCurFloor) / 9.f, -1.f, 1.f);
		Obs[11] = (!D.bHunterIndoors && BldgApproachDist2DM <= 85.f) ? 1.0f : 0.f;
		Obs[12] = (D.bHunterIndoors && D.HunterCurFloor < D.HunterMaxFloors) ? 1.0f : 0.f;
		Obs[13] = (D.bHunterIndoors && D.HunterCurFloor > 1) ? 1.0f : 0.f;
		Obs[14] = (D.bHunterIndoors && DoneRoomsOnFloor < 2) ? 1.0f : 0.f;
		Obs[15] = D.bHunterIndoors ? FMath::Clamp(static_cast<float>(DoneRoomsOnFloor) / 2.f, 0.f, 1.f) : 0.f;
		Obs[16] = FMath::Clamp(static_cast<float>(VisitedFloorsCnt) / static_cast<float>(FMath::Max(1, D.HunterMaxFloors)), 0.f, 1.f);
		Obs[17] = (D.HunterNumStairwells > 1 && !(D.HunterVisitedSwMask & OtherSwBit)) ? 1.0f : 0.f;
		Obs[18] = FMath::Clamp(D.HP / 62.f, 0.f, 1.f);
		Obs[19] = FMath::Clamp(D.Age / 120.f, 0.f, 1.f);
		Obs[20] = (D.HunterSlot == 0) ? 1.0f : 0.f;
		Obs[21] = (D.HunterSlot == 1) ? 1.0f : 0.f;

		HunterPolicy.Infer(Obs, 0.20f, D.HunterNavAct, D.HunterFlightAct, D.HunterPpoVal);
		if (HunterPolicy.GetNavNamesRu().IsValidIndex(D.HunterNavAct))
		{
			D.HunterLastDecisionRu = HunterPolicy.GetNavNamesRu()[D.HunterNavAct];
		}
	}

	// Flight speed profile from head_flight (0..3)
	static const float ProfileSpeeds[4] = {22.0f, 31.5f, 8.5f, 37.5f};
	OutCruiseMps = ProfileSpeeds[FMath::Clamp(D.HunterFlightAct, 0, 3)];

	// 3) Execute PPO head_nav action (0..6) in real 3D pripyat coordinates
	if (D.HunterNavAct == 6 && bHasVisualLock)
	{
		// ТЕРМИНАЛЬНАЯ АТАКА ГГ
		D.HunterPhase = EHunterFpvPhase::TerminalAttack;
		D.bTerminal = true;
		OutWp = PlayerEye;
		const float DistToEyeM = FVector::Dist(D.Quad.PosCm, PlayerEye) * 0.01f;
		if (!D.bHunterIndoors && DistToEyeM > 14.f)
		{
			const float WeaveFade = FMath::Clamp((DistToEyeM - 14.f) / 24.f, 0.f, 1.f);
			const FVector FwdT = (PlayerEye - D.Quad.PosCm).GetSafeNormal2D();
			const FVector PerpT(-FwdT.Y, FwdT.X, 0.f);
			const float LatCm = FMath::Sin(D.Age * 4.2f + static_cast<float>(D.HunterSlot) * 2.1f) * 380.f * WeaveFade;
			FVector CandT = PlayerEye + PerpT * LatCm;
			const float GroundT = Mgr ? Mgr->FastGroundZ(CandT.X, CandT.Y) : (PlayerEye.Z - 125.f);
			if (CandT.Z < GroundT + 220.f) CandT.Z = GroundT + 220.f;
			if (HasClearRayIgnoringBreach(D.Quad.PosCm, CandT))
			{
				OutWp = CandT;
			}
		}
		OutCruiseMps = D.bHunterIndoors ? 13.5f : ((DistToEyeM < 22.f) ? 25.0f : 36.5f);
		if (DistToEyeM < 20.f)
		{
			const FVector TermDir = (OutWp - D.Quad.PosCm).GetSafeNormal();
			if (!TermDir.IsNearlyZero())
			{
				D.Quad.VelMps = FMath::Lerp(D.Quad.VelMps, TermDir * OutCruiseMps, FMath::Min(1.f, Dt * 9.5f));
			}
		}
		D.HunterActiveWp = OutWp;
		D.TargetWorldLoc = OutWp;
		return;
	}

	D.bTerminal = false;
	const float Dist2DToEnt = FVector::Dist2D(D.Quad.PosCm, Ent1Pt);

	const FP6IndoorArchetypeTemplate TArch = IndoorTemplates.FindRef(BType);
	float CosB = 1.f, SinB = 0.f, HxB = 1000.f, HyB = 1000.f, SxB = 0.f, LyLandB = 0.f, LyInterB = 0.f;
	float DroneLocX = 0.f, DroneLocY = 0.f;
	if (BDesc)
	{
		const float YrB = FMath::DegreesToRadians(BDesc->YawDeg);
		CosB = FMath::Cos(YrB);
		SinB = FMath::Sin(YrB);
		const float WorldDx = FMath::Max(500.f, BDesc->BoxMax.X - BDesc->BoxMin.X);
		const float WorldDy = FMath::Max(500.f, BDesc->BoxMax.Y - BDesc->BoxMin.Y);
		const bool bDiagWide = (BType == TEXT("wide_building") && FMath::Abs(SinB) > 0.25f && FMath::Abs(CosB) > 0.25f);
		HxB = (BType == TEXT("wide_building")) ? (bDiagWide ? 4332.f : FMath::Max(WorldDx, WorldDy) * 0.5f) : (WorldDx * 0.5f);
		HyB = (BType == TEXT("wide_building")) ? (bDiagWide ? 936.f : FMath::Min(WorldDx, WorldDy) * 0.5f) : (WorldDy * 0.5f);
		const int32 SwNumB = FMath::Max(1, TArch.StairwellXNorm.Num());
		SxB = TArch.StairwellXNorm[FMath::Abs(D.HunterStairwellIdx) % SwNumB] * HxB;
		LyLandB = TArch.LandingYNorm * HyB;
		LyInterB = TArch.InterLandingYNorm * HyB;
		const FVector RelPos = D.Quad.PosCm - BDesc->CenterWorld;
		DroneLocX = RelPos.X * CosB + RelPos.Y * SinB;
		DroneLocY = -RelPos.X * SinB + RelPos.Y * CosB;
	}
	auto ToWB = [&](float Lx, float Ly, float Wz) -> FVector
	{
		return BDesc
			? FVector(BDesc->CenterWorld.X + Lx * CosB - Ly * SinB, BDesc->CenterWorld.Y + Lx * SinB + Ly * CosB, Wz)
			: FVector(D.SearchAnchorLoc.X + Lx, D.SearchAnchorLoc.Y + Ly, Wz);
	};

	const float RoomWallAbsDx = FMath::Max(195.f, FMath::Abs(TArch.DoorwayDxCm[1]) - 35.f);
	auto EnterFloor1 = [&](const FVector& FoyerPt)
	{
		D.bHunterIndoors = true;
		D.HunterCurFloor = 1;
		D.HunterStairStage = 0;
		D.HunterVisitedSwMask |= static_cast<uint8>(1u << (D.HunterStairwellIdx % 2));
		D.HunterVisitedFloorsMask |= (1u << (SwFloorBitOffset + 0));
		D.HunterIndoorStuckT = 0.f;
		D.HunterPpoTimer = 0.5f;
		D.Quad.PosCm = FoyerPt;
		D.Quad.VelMps = FVector(0.f, 0.f, 1.5f);
		D.HunterStuckRefPos = D.Quad.PosCm;
		if (!D.bHunterCountedIndoorEntry)
		{
			D.bHunterCountedIndoorEntry = true;
			++TotalHunterIndoorEntries;
		}
	};

	const bool bNorthOfP6 = (!D.bHunterIndoors && D.Quad.PosCm.Y < 11800.f);

	auto GetTrueBldgHalfExt = [](const FP6BuildingDesc& BD, float& OutHx, float& OutHy, float& OutYawDeg)
	{
		const float SinY = FMath::Sin(FMath::DegreesToRadians(BD.YawDeg));
		const float CosY = FMath::Cos(FMath::DegreesToRadians(BD.YawDeg));
		const bool bDiagWide = (BD.bIsResidential && BD.NumWings > 1 && FMath::Abs(SinY) > 0.25f && FMath::Abs(CosY) > 0.25f);
		if (bDiagWide)
		{
			OutHx = 4332.f * FMath::Max(BD.ScaleXYZ.X, 0.5f);
			OutHy = 936.f * FMath::Max(BD.ScaleXYZ.Y, 0.5f);
			OutYawDeg = BD.YawDeg;
		}
		else
		{
			OutHx = FMath::Max(350.f, (BD.BoxMax.X - BD.BoxMin.X) * 0.5f);
			OutHy = FMath::Max(350.f, (BD.BoxMax.Y - BD.BoxMin.Y) * 0.5f);
			OutYawDeg = 0.f;
		}
	};

	auto SegmentHitsLocalBox2D = [](const FVector2D& A, const FVector2D& B, float Hx, float Hy) -> bool
	{
		const FVector2D D2 = B - A;
		float TMin = 0.f;
		float TMax = 1.f;
		auto ClipAxis = [&](float P, float Dir, float Half) -> bool
		{
			if (FMath::Abs(Dir) < 1e-4f)
			{
				return (P >= -Half && P <= Half);
			}
			float T0 = (-Half - P) / Dir;
			float T1 = (Half - P) / Dir;
			if (T0 > T1)
			{
				const float Tmp = T0;
				T0 = T1;
				T1 = Tmp;
			}
			TMin = FMath::Max(TMin, T0);
			TMax = FMath::Min(TMax, T1);
			return TMin <= TMax;
		};
		return ClipAxis(A.X, D2.X, Hx) && ClipAxis(A.Y, D2.Y, Hy);
	};

	auto IsWorldXYInsideAnyBldg = [&](const FVector2D& WXY, float PadCm) -> bool
	{
		if (!Mgr) return false;
		for (const auto& Kv : Mgr->GetScenario().Buildings)
		{
			const FP6BuildingDesc& BD = Kv.Value;
			if (BD.BoxMax.Z < 300.f) continue;
			float Hx = 0.f, Hy = 0.f, UseYawDeg = 0.f;
			GetTrueBldgHalfExt(BD, Hx, Hy, UseYawDeg);
			const float Rad = FMath::DegreesToRadians(UseYawDeg);
			const float C = FMath::Cos(Rad), S = FMath::Sin(Rad);
			const float Dx = WXY.X - BD.CenterWorld.X;
			const float Dy = WXY.Y - BD.CenterWorld.Y;
			const float Lx = Dx * C + Dy * S;
			const float Ly = -Dx * S + Dy * C;
			if (FMath::Abs(Lx) <= Hx + PadCm && FMath::Abs(Ly) <= Hy + PadCm) return true;
		}
		return false;
	};

	auto ComputeLowStreetDetourWp = [&](const FVector& TargetWp, FVector& OutDetourWp) -> bool
	{
		if (!Mgr) return false;
		const FVector SegDir2D = (TargetWp - D.Quad.PosCm).GetSafeNormal2D();
		if (SegDir2D.IsNearlyZero()) return false;
		float BestProj = 1e18f;
		FVector ChosenWorld = FVector::ZeroVector;
		bool bFound = false;

		for (const auto& Kv : Mgr->GetScenario().Buildings)
		{
			const FP6BuildingDesc& BD = Kv.Value;
			if (BD.BoxMax.Z < 300.f) continue;
			float Hx = 0.f, Hy = 0.f, UseYawDeg = 0.f;
			GetTrueBldgHalfExt(BD, Hx, Hy, UseYawDeg);
			const float Rad = FMath::DegreesToRadians(UseYawDeg);
			const float C = FMath::Cos(Rad);
			const float S = FMath::Sin(Rad);
			auto ToLocal = [&](const FVector& W) -> FVector2D
			{
				const float Dx = W.X - BD.CenterWorld.X;
				const float Dy = W.Y - BD.CenterWorld.Y;
				return FVector2D(Dx * C + Dy * S, -Dx * S + Dy * C);
			};
			auto ToWorldXY = [&](const FVector2D& L) -> FVector2D
			{
				return FVector2D(BD.CenterWorld.X + L.X * C - L.Y * S, BD.CenterWorld.Y + L.X * S + L.Y * C);
			};

			const FVector2D P2 = ToLocal(D.Quad.PosCm);
			const FVector2D T2 = ToLocal(TargetWp);
			if (!SegmentHitsLocalBox2D(P2, T2, Hx + 220.f, Hy + 220.f)) continue;

			const float Proj = FVector::DotProduct(BD.CenterWorld - D.Quad.PosCm, SegDir2D);
			if (Proj >= BestProj) continue;

			const float Cx = Hx + 680.f;
			const float Cy = Hy + 680.f;
			const FVector2D Corners[4] = {
				FVector2D(Cx, Cy), FVector2D(-Cx, Cy), FVector2D(Cx, -Cy), FVector2D(-Cx, -Cy)
			};
			float BestScore = 1e18f;
			FVector2D BestCornerW = FVector2D::ZeroVector;
			bool bCornerOk = false;
			for (int32 k = 0; k < 4; ++k)
			{
				if (FVector2D::Distance(P2, Corners[k]) < 260.f) continue;
				const FVector2D CandWorldXY = ToWorldXY(Corners[k]);
				if (IsWorldXYInsideAnyBldg(CandWorldXY, 220.f)) continue;
				const bool bClear1 = !SegmentHitsLocalBox2D(P2, Corners[k], Hx + 180.f, Hy + 180.f);
				if (!bClear1) continue;
				const bool bClear2 = !SegmentHitsLocalBox2D(Corners[k], T2, Hx + 180.f, Hy + 180.f);
				const float Score = (bClear2 ? -1e6f : 0.f) + FVector2D::Distance(P2, Corners[k]) * 0.45f + FVector2D::Distance(Corners[k], T2);
				if (Score < BestScore)
				{
					BestScore = Score;
					BestCornerW = CandWorldXY;
					bCornerOk = true;
				}
			}
			if (bCornerOk)
			{
				BestProj = Proj;
				const float GZ = Mgr->FastGroundZ(BestCornerW.X, BestCornerW.Y);
				ChosenWorld = FVector(BestCornerW.X, BestCornerW.Y, GZ + (bNorthOfP6 ? 3350.f : 340.f));
				bFound = true;
			}
		}
		if (bFound)
		{
			OutDetourWp = ChosenWorld;
		}
		return bFound;
	};

	auto FlyPortalApproach = [&](const FVector& TargetEnt, const FVector& TargetLand, bool bAllowFloor1Entry) -> bool
	{
		FVector OutNorm2D = (TargetEnt - TargetLand).GetSafeNormal2D();
		if (OutNorm2D.IsNearlyZero())
		{
			OutNorm2D = (D.Quad.PosCm - TargetEnt).GetSafeNormal2D();
			if (OutNorm2D.IsNearlyZero()) OutNorm2D = FVector(0.f, 1.f, 0.f);
		}
		const FVector StagePt = bAllowFloor1Entry ? (TargetEnt + OutNorm2D * 540.f) : TargetEnt;
		const float FwdFromEntCm = bAllowFloor1Entry
			? FVector::DotProduct(FVector(D.Quad.PosCm.X - TargetEnt.X, D.Quad.PosCm.Y - TargetEnt.Y, 0.f), OutNorm2D)
			: 600.f;
		const bool bClearToStage = HasClearRayIgnoringBreach(D.Quad.PosCm, StagePt + FVector(0.f, 0.f, 60.f));

		// Clear District P4 9-story background roofs before dropping into P6 street canyons
		if (bNorthOfP6)
		{
			const float GZHere = Mgr ? Mgr->FastGroundZ(D.Quad.PosCm.X, D.Quad.PosCm.Y) : BBaseZ;
			OutWp = FVector(StagePt.X, FMath::Max(StagePt.Y, 12400.f), GZHere + 3350.f);
			OutCruiseMps = 33.5f;
			return false;
		}

		// Phase A: Low-altitude street-canyon OBB corner routing (stay under rooftop AA)
		if (FwdFromEntCm < -100.f || (!bClearToStage && FVector::Dist2D(D.Quad.PosCm, StagePt) > 420.f))
		{
			FVector StreetDetourWp;
			const bool bHasDetour = ComputeLowStreetDetourWp(StagePt, StreetDetourWp);
			if (!bHasDetour)
			{
				if (BDesc && FwdFromEntCm < -100.f)
				{
					const float SideSign = (DroneLocX >= 0.f) ? 1.f : -1.f;
					const float EntSign = (LyLandB >= 0.f) ? 1.f : -1.f;
					const float GZ = Mgr ? Mgr->FastGroundZ(TargetEnt.X, TargetEnt.Y) : BBaseZ;
					StreetDetourWp = ToWB(SideSign * (HxB + 650.f), EntSign * (HyB + 650.f), GZ + 340.f);
				}
				else
				{
					StreetDetourWp = FVector(StagePt.X, StagePt.Y, (Mgr ? Mgr->FastGroundZ(StagePt.X, StagePt.Y) : BBaseZ) + 340.f);
				}
			}
			OutWp = StreetDetourWp;
			OutCruiseMps = 31.5f;
			const FVector StreetDir = (OutWp - D.Quad.PosCm).GetSafeNormal();
			if (!StreetDir.IsNearlyZero())
			{
				D.Quad.VelMps = FMath::Lerp(D.Quad.VelMps, StreetDir * OutCruiseMps, FMath::Min(1.f, Dt * 8.5f));
			}
			return false;
		}

		// Phase B: Unobstructed in front courtyard -> drop to StagePt below canopy height, then fly straight perpendicular into doorway
		const float LatOffCm = bAllowFloor1Entry
			? FMath::Abs(OutNorm2D.X * (D.Quad.PosCm.Y - TargetEnt.Y) - OutNorm2D.Y * (D.Quad.PosCm.X - TargetEnt.X))
			: 0.f;
		const float HeightAboveEntCm = D.Quad.PosCm.Z - TargetEnt.Z;

		if (bAllowFloor1Entry && FwdFromEntCm > 360.f && (LatOffCm > 150.f || FMath::Abs(HeightAboveEntCm) > 85.f))
		{
			OutWp = StagePt;
		}
		else if (!bAllowFloor1Entry || FVector::Dist2D(D.Quad.PosCm, TargetEnt) > 220.f)
		{
			OutWp = TargetEnt;
		}
		else
		{
			OutWp = FVector(TargetLand.X, TargetLand.Y, TargetEnt.Z);
		}

		const float DistToEntCm = FVector::Dist(D.Quad.PosCm, TargetEnt);
		if (DistToEntCm < 1600.f)
		{
			OutCruiseMps = FMath::Clamp(FVector::Dist(D.Quad.PosCm, OutWp) * 0.0075f, 8.0f, 14.5f);
			const FVector ApproachDir = (OutWp - D.Quad.PosCm).GetSafeNormal();
			if (!ApproachDir.IsNearlyZero())
			{
				D.Quad.VelMps = FMath::Lerp(D.Quad.VelMps, ApproachDir * OutCruiseMps, FMath::Min(1.f, Dt * 9.5f));
			}
		}
		else
		{
			OutCruiseMps = FMath::Max(OutCruiseMps, 24.0f);
		}

		const bool bCaptured = bAllowFloor1Entry && (
			(FVector::Dist(D.Quad.PosCm, TargetLand) <= 520.f) ||
			(FVector::Dist2D(D.Quad.PosCm, TargetEnt) <= 500.f && FMath::Abs(D.Quad.PosCm.Z - TargetEnt.Z) <= 165.f && LatOffCm <= 195.f));
		if (bCaptured)
		{
			EnterFloor1(TargetLand);
		}
		return bCaptured;
	};

	if (D.HunterNavAct == 0)
	{
		// ОБХОД ПВО В ТЕНИ ДОМОВ (nap-of-the-earth transit via strictly-ahead intermediate building flank)
		D.HunterPhase = (Dist2DToEnt > 9800.f) ? EHunterFpvPhase::TransitToSector : EHunterFpvPhase::OutdoorSearch;
		FVector ShadowTargetXY = Ent1Pt;
		if (Mgr && Dist2DToEnt > 5500.f)
		{
			float BestScore = 1e12f;
			const FVector TowardDir = (Ent1Pt - D.Quad.PosCm).GetSafeNormal2D();
			for (const auto& Kv : Mgr->GetScenario().Buildings)
			{
				if (Kv.Key == CandBK) continue;
				const FVector& Ctr = Kv.Value.CenterWorld;
				const float Proj = FVector::DotProduct(Ctr - D.Quad.PosCm, TowardDir);
				if (Proj <= 2200.f || Proj >= Dist2DToEnt - 2500.f) continue;
				const FVector Perp = FVector(-TowardDir.Y, TowardDir.X, 0.f) * ((D.HunterSlot == 1) ? -1.f : 1.f);
				const float Rad = FMath::Max(Kv.Value.BoxMax.X - Kv.Value.BoxMin.X, Kv.Value.BoxMax.Y - Kv.Value.BoxMin.Y) * 0.5f + 460.f;
				const FVector Cand = FVector(Ctr.X, Ctr.Y, BBaseZ) + Perp * Rad;
				const float S = FVector::Dist2D(Cand, D.Quad.PosCm) * 0.45f + FVector::Dist2D(Cand, Ent1Pt);
				if (S < BestScore)
				{
					BestScore = S;
					ShadowTargetXY = Cand;
				}
			}
		}
		const FVector ToT2D = FVector(ShadowTargetXY.X - D.Quad.PosCm.X, ShadowTargetXY.Y - D.Quad.PosCm.Y, 0.f);
		const float D2D = ToT2D.Size();
		const FVector StepXY = (D2D > 13500.f) ? (D.Quad.PosCm + (ToT2D / D2D) * 13500.f) : ShadowTargetXY;
		const float GroundHere = Mgr ? Mgr->FastGroundZ(D.Quad.PosCm.X, D.Quad.PosCm.Y) : BBaseZ;
		const float GroundStep = Mgr ? Mgr->FastGroundZ(StepXY.X, StepXY.Y) : GroundHere;
		const float BaseAgl = (D.HunterFlightAct == 0) ? 420.f : 520.f;
		const float FlareZ = ((D.Quad.PosCm.Z - GroundHere) < 2200.f) ? FMath::Clamp(-D.Quad.VelMps.Z * 45.f, 0.f, 650.f) : 0.f;
		OutWp = FVector(StepXY.X, StepXY.Y, FMath::Max(GroundHere, GroundStep) + (bNorthOfP6 ? 3350.f : (BaseAgl + FlareZ)));
		if (!bNorthOfP6 && Dist2DToEnt <= 9500.f)
		{
			FVector LowDetour;
			if (ComputeLowStreetDetourWp(Ent1Pt, LowDetour))
			{
				OutWp = LowDetour;
			}
		}
	}
	else if (D.HunterNavAct == 1 || (D.HunterNavAct == 6 && !bHasVisualLock))
	{
		// ПОИСК ФАСАДА И ОКОН
		if (D.bHunterIndoors)
		{
			D.HunterPhase = EHunterFpvPhase::PortalEntry;
			OutWp = LandCur;
		}
		else
		{
			D.HunterPhase = EHunterFpvPhase::OutdoorSearch;
			if (!D.bHunterCountedOutdoorSearch)
			{
				D.bHunterCountedOutdoorSearch = true;
				++TotalHunterOutdoorSearches;
			}
			D.HunterOrbitAngleRad += (0.62f + 0.12f * static_cast<float>(D.HunterSlot)) * Dt * ((D.HunterSlot == 1) ? -1.f : 1.f);
			const FVector Ctr = BDesc ? BDesc->CenterWorld : D.SearchAnchorLoc;
			const float Rad = BDesc ? (FMath::Max(BDesc->BoxMax.X - BDesc->BoxMin.X, BDesc->BoxMax.Y - BDesc->BoxMin.Y) * 0.5f + 1100.f) : 1850.f;
			const float OrbitX = Ctr.X + FMath::Cos(D.HunterOrbitAngleRad) * Rad;
			const float OrbitY = Ctr.Y + FMath::Sin(D.HunterOrbitAngleRad) * Rad;
			const float GroundOrb = Mgr ? Mgr->FastGroundZ(OrbitX, OrbitY) : BBaseZ;
			OutWp = FVector(OrbitX, OrbitY, GroundOrb + (bNorthOfP6 ? 3350.f : 480.f));
			if (!bNorthOfP6)
			{
				if (IsWorldXYInsideAnyBldg(FVector2D(OutWp.X, OutWp.Y), 260.f))
				{
					D.HunterOrbitAngleRad += 0.45f;
					const float AdjX = Ctr.X + FMath::Cos(D.HunterOrbitAngleRad) * Rad;
					const float AdjY = Ctr.Y + FMath::Sin(D.HunterOrbitAngleRad) * Rad;
					OutWp = FVector(AdjX, AdjY, (Mgr ? Mgr->FastGroundZ(AdjX, AdjY) : BBaseZ) + 480.f);
				}
				FVector OrbitDetour;
				if (ComputeLowStreetDetourWp(OutWp, OrbitDetour))
				{
					OutWp = OrbitDetour;
				}
			}
		}
	}
	else if (D.HunterNavAct == 2)
	{
		// ВХОД В ПОДЪЕЗД / ОКНО (всегда вход с 1-го этажа на уровне земли)
		if (Mgr && !CandBK.IsEmpty())
		{
			Mgr->UncullBuildingInteriorsForKey(CandBK);
		}
		if (!D.bHunterCountedBuildingSearch)
		{
			D.bHunterCountedBuildingSearch = true;
			++TotalHunterBuildingSearches;
		}
		if (!D.bHunterIndoors)
		{
			D.HunterPhase = EHunterFpvPhase::PortalEntry;
			FlyPortalApproach(Ent1Pt, Land1Pt, bAnchorInsideBldg || D.bHunterCheckedOutdoorAnchor);
		}
		else
		{
			D.HunterPhase = EHunterFpvPhase::PortalEntry;
			OutWp = LandCur;
			OutCruiseMps = FMath::Min(OutCruiseMps, 8.5f);
		}
	}
	else if (D.HunterNavAct == 3 || D.HunterNavAct == 4)
	{
		// ЛЕСТНИЦА ВВЕРХ (+1 ЭТ.) / ЛЕСТНИЦА ВНИЗ (-1 ЭТ.)
		D.HunterPhase = EHunterFpvPhase::PortalEntry;
		if (!D.bHunterIndoors)
		{
			FlyPortalApproach(Ent1Pt, Land1Pt, bAnchorInsideBldg || D.bHunterCheckedOutdoorAnchor);
		}
		else
		{
			const float FlChestZ = LandCur.Z;
			const FVector LandChest(LandCur.X, LandCur.Y, FlChestZ);
			const FVector DoorLPt = BDesc ? ToWB(SxB + TArch.DoorwayDxCm[0], LyLandB + TArch.DoorwayDyCm, FlChestZ) : FMath::Lerp(LandChest, RoomLPt, 0.48f);
			const FVector DoorRPt = BDesc ? ToWB(SxB + TArch.DoorwayDxCm[1], LyLandB + TArch.DoorwayDyCm, FlChestZ) : FMath::Lerp(LandChest, RoomRPt, 0.48f);
			const int32 DeltaFl = (D.HunterNavAct == 3) ? 1 : -1;
			const int32 NextFl = FMath::Clamp(D.HunterCurFloor + DeltaFl, 1, D.HunterMaxFloors);
			if (BDesc && FMath::Abs(DroneLocX - SxB) > RoomWallAbsDx)
			{
				// Exit apartment room through its doorway back onto stairwell landing before climbing/descending
				OutCruiseMps = FMath::Min(OutCruiseMps, 8.5f);
				const FVector ExitDoor = (DroneLocX < SxB) ? DoorLPt : DoorRPt;
				OutWp = (FVector::Dist2D(D.Quad.PosCm, ExitDoor) > 150.f && FMath::Abs(DroneLocX - SxB) > (RoomWallAbsDx + 60.f)) ? ExitDoor : LandChest;
			}
			else if (NextFl == D.HunterCurFloor)
			{
				D.HunterStairStage = 0;
				OutWp = LandChest;
			}
			else
			{
				FVector NEnt, NLand, NInter, Dummy;
				ComputeHunterStairwellPoints(CandBK, D.HunterStairwellIdx, NextFl, NEnt, NLand, NInter, Dummy, Dummy);
				const float LaneSign1 = (DeltaFl > 0) ? -1.f : 1.f;
				const float LaneSign2 = -LaneSign1;
				const FVector MidInterPt = BDesc
					? ToWB(SxB + LaneSign1 * 118.f, LyInterB, 0.5f * (LandCur.Z + NLand.Z) - 45.f)
					: FVector(InterCur.X, InterCur.Y, 0.5f * (LandCur.Z + NLand.Z) - 45.f);
				const FVector NLandPt = BDesc
					? ToWB(SxB + LaneSign2 * 85.f, LyLandB, NLand.Z)
					: FVector(NLand.X, NLand.Y, NLand.Z);
				OutCruiseMps = FMath::Min(OutCruiseMps, 8.5f);
				if (D.HunterStairStage == 0)
				{
					OutWp = MidInterPt;
					if (FVector::Dist(D.Quad.PosCm, MidInterPt) <= 285.f)
					{
						D.HunterStairStage = 1;
					}
				}
				else
				{
					OutWp = NLandPt;
					if (FVector::Dist(D.Quad.PosCm, NLandPt) <= 285.f)
					{
						D.HunterCurFloor = NextFl;
						D.HunterStairStage = 0;
						D.HunterVisitedFloorsMask |= (1u << (SwFloorBitOffset + FMath::Clamp(D.HunterCurFloor - 1, 0, 15)));
						D.HunterPpoTimer = 0.5f;
						++TotalHunterStairTransitions;
					}
				}
			}
		}
	}
	else // D.HunterNavAct == 5: ОСМОТР КОМНАТ / 2-Й ПОДЪЕЗД
	{
		D.HunterPhase = EHunterFpvPhase::PortalEntry;
		if (!D.bHunterIndoors)
		{
			if (D.HunterNumStairwells > 1 && (D.HunterVisitedSwMask & (1u << (D.HunterStairwellIdx % 2))))
			{
				const int32 NextSw = 1 - (D.HunterStairwellIdx % 2);
				FVector Ent2, Land2, Dummy;
				ComputeHunterStairwellPoints(CandBK, NextSw, 1, Ent2, Land2, Dummy, Dummy, Dummy);
				if (FlyPortalApproach(Ent2, Land2, false))
				{
					D.HunterStairwellIdx = NextSw;
					D.HunterGoalFloor = EstTargetFloor;
					EnterFloor1(Land2);
				}
			}
			else
			{
				FlyPortalApproach(Ent1Pt, Land1Pt, bAnchorInsideBldg || D.bHunterCheckedOutdoorAnchor);
			}
		}
		else
		{
			OutCruiseMps = FMath::Min(OutCruiseMps, 8.5f);
			D.HunterStairStage = 0;
			const int32 FlClamped = FMath::Clamp(D.HunterCurFloor - 1, 0, 7);
			const uint32 BitL = 1u << (SwFloorBitOffset + FlClamped * 2);
			const uint32 BitR = 1u << (SwFloorBitOffset + FlClamped * 2 + 1);

			const float FlChestZ = LandCur.Z;
			const FVector LandChest(LandCur.X, LandCur.Y, FlChestZ);
			const FVector RoomLChest(RoomLPt.X, RoomLPt.Y, FlChestZ);
			const FVector RoomRChest(RoomRPt.X, RoomRPt.Y, FlChestZ);
			const FVector DoorLPt = BDesc
				? ToWB(SxB + TArch.DoorwayDxCm[0], LyLandB + TArch.DoorwayDyCm, FlChestZ)
				: FVector(FMath::Lerp(LandCur.X, RoomLPt.X, 0.48f), FMath::Lerp(LandCur.Y, RoomLPt.Y, 0.48f), FlChestZ);
			const FVector DoorRPt = BDesc
				? ToWB(SxB + TArch.DoorwayDxCm[1], LyLandB + TArch.DoorwayDyCm, FlChestZ)
				: FVector(FMath::Lerp(LandCur.X, RoomRPt.X, 0.48f), FMath::Lerp(LandCur.Y, RoomRPt.Y, 0.48f), FlChestZ);

			if (!(D.HunterRoomsMask & BitL))
			{
				if (BDesc && (DroneLocX - SxB) > RoomWallAbsDx)
				{
					OutWp = (FVector::Dist2D(D.Quad.PosCm, DoorRPt) > 150.f && (DroneLocX - SxB) > (RoomWallAbsDx + 60.f)) ? DoorRPt : LandChest;
				}
				else
				{
					OutWp = (FVector::Dist2D(D.Quad.PosCm, RoomLChest) > 300.f && FVector::Dist2D(D.Quad.PosCm, DoorLPt) > 170.f) ? DoorLPt : RoomLChest;
					if (FVector::Dist(D.Quad.PosCm, RoomLChest) <= 175.f)
					{
						D.HunterRoomsMask |= BitL;
						D.HunterPpoTimer = 0.5f;
						++TotalHunterRoomsChecked;
					}
				}
			}
			else if (!(D.HunterRoomsMask & BitR))
			{
				if (BDesc && (DroneLocX - SxB) < -RoomWallAbsDx)
				{
					OutWp = (FVector::Dist2D(D.Quad.PosCm, DoorLPt) > 150.f && (SxB - DroneLocX) > (RoomWallAbsDx + 60.f)) ? DoorLPt : LandChest;
				}
				else
				{
					OutWp = (FVector::Dist2D(D.Quad.PosCm, RoomRChest) > 300.f && FVector::Dist2D(D.Quad.PosCm, DoorRPt) > 170.f) ? DoorRPt : RoomRChest;
					if (FVector::Dist(D.Quad.PosCm, RoomRChest) <= 175.f)
					{
						D.HunterRoomsMask |= BitR;
						D.HunterPpoTimer = 0.5f;
						++TotalHunterRoomsChecked;
					}
				}
			}
			else if (D.HunterGoalFloor == D.HunterCurFloor && D.HunterNumStairwells > 1 && !(D.HunterVisitedSwMask & (1u << (1 - (D.HunterStairwellIdx % 2)))))
			{
				// Exit via stairwell 1 entrance to exterior facade, then cross to stairwell #2
				OutWp = Ent1Pt;
				if (FVector::Dist(D.Quad.PosCm, Ent1Pt) <= 420.f)
				{
					D.bHunterIndoors = false;
				}
			}
			else
			{
				OutWp = LandChest;
			}
		}
	}

	// Physical 3D corkscrew evasion weave under fast outdoor profiles (head_flight == 1 or 3) during outdoor transit
	if (!D.bHunterIndoors && (D.HunterFlightAct == 1 || D.HunterFlightAct == 3) && D.HunterPhase != EHunterFpvPhase::PortalEntry && D.HunterPhase != EHunterFpvPhase::TerminalAttack && BldgApproachDist2DM > 48.f)
	{
		const float AmpCm = (D.HunterFlightAct == 1) ? 950.f : 650.f;
		const FVector Fwd2D = (OutWp - D.Quad.PosCm).GetSafeNormal2D();
		const FVector Perp2D(-Fwd2D.Y, Fwd2D.X, 0.f);
		const FVector WeaveOff = Perp2D * (FMath::Sin(D.Age * 2.8f + static_cast<float>(D.HunterSlot) * 2.1f) * AmpCm)
			+ FVector(0.f, 0.f, FMath::Cos(D.Age * 3.4f + static_cast<float>(D.HunterSlot)) * 240.f);
		FVector CandidateWeaveWp = OutWp + WeaveOff;
		const float GroundAtWp = Mgr ? Mgr->FastGroundZ(CandidateWeaveWp.X, CandidateWeaveWp.Y) : BBaseZ;
		if (CandidateWeaveWp.Z < GroundAtWp + 320.f) CandidateWeaveWp.Z = GroundAtWp + 320.f;
		if (HasClearRayIgnoringBreach(D.Quad.PosCm, CandidateWeaveWp))
		{
			OutWp = CandidateWeaveWp;
		}
	}

	// 4) All-phase wall-parallel street-whisker (±38°, ±72°, ±95°) + climb fallback
	const bool bAllowOutdoorWhisker = !D.bHunterIndoors &&
		D.HunterPhase != EHunterFpvPhase::TerminalAttack &&
		!(D.HunterPhase == EHunterFpvPhase::PortalEntry && FVector::Dist2D(D.Quad.PosCm, Ent1Pt) <= 750.f) &&
		(FVector::DistSquared(D.Quad.PosCm, OutWp) > 350.f * 350.f);
	if (bAllowOutdoorWhisker)
	{
		const FVector AimDir = (OutWp - D.Quad.PosCm).GetSafeNormal();
		if (!AimDir.IsNearlyZero() && !HasClearRayIgnoringBreach(D.Quad.PosCm, D.Quad.PosCm + AimDir * 950.f))
		{
			const FVector R38 = FFpvAcroQuadState::RotAxis(AimDir, FVector::UpVector, FMath::DegreesToRadians(38.f));
			const FVector L38 = FFpvAcroQuadState::RotAxis(AimDir, FVector::UpVector, FMath::DegreesToRadians(-38.f));
			const FVector R72 = FFpvAcroQuadState::RotAxis(AimDir, FVector::UpVector, FMath::DegreesToRadians(72.f));
			const FVector L72 = FFpvAcroQuadState::RotAxis(AimDir, FVector::UpVector, FMath::DegreesToRadians(-72.f));
			const FVector R95 = FFpvAcroQuadState::RotAxis(AimDir, FVector::UpVector, FMath::DegreesToRadians(95.f));
			const FVector L95 = FFpvAcroQuadState::RotAxis(AimDir, FVector::UpVector, FMath::DegreesToRadians(-95.f));
			const FVector ToGoal2DW = (OutWp - D.Quad.PosCm).GetSafeNormal2D();
			const bool bPreferRight95 = (FVector::DotProduct(R95, ToGoal2DW) >= FVector::DotProduct(L95, ToGoal2DW));
			const FVector First95 = bPreferRight95 ? R95 : L95;
			const FVector Second95 = bPreferRight95 ? L95 : R95;

			if (HasClearRayIgnoringBreach(D.Quad.PosCm, D.Quad.PosCm + R38 * 950.f))
			{
				OutWp = D.Quad.PosCm + R38 * 950.f;
			}
			else if (HasClearRayIgnoringBreach(D.Quad.PosCm, D.Quad.PosCm + L38 * 950.f))
			{
				OutWp = D.Quad.PosCm + L38 * 950.f;
			}
			else if (HasClearRayIgnoringBreach(D.Quad.PosCm, D.Quad.PosCm + R72 * 950.f))
			{
				OutWp = D.Quad.PosCm + R72 * 950.f;
			}
			else if (HasClearRayIgnoringBreach(D.Quad.PosCm, D.Quad.PosCm + L72 * 950.f))
			{
				OutWp = D.Quad.PosCm + L72 * 950.f;
			}
			else if (HasClearRayIgnoringBreach(D.Quad.PosCm, D.Quad.PosCm + First95 * 950.f))
			{
				OutWp = D.Quad.PosCm + First95 * 950.f;
			}
			else if (HasClearRayIgnoringBreach(D.Quad.PosCm, D.Quad.PosCm + Second95 * 950.f))
			{
				OutWp = D.Quad.PosCm + Second95 * 950.f;
			}
			else
			{
				OutWp = D.Quad.PosCm + FVector(0.f, 0.f, bNorthOfP6 ? 900.f : 520.f) + AimDir * 350.f;
			}
			OutCruiseMps = FMath::Max(OutCruiseMps, 28.0f);
		}
	}

	if (D.bHunterIndoors && D.HunterPhase != EHunterFpvPhase::TerminalAttack)
	{
		OutCruiseMps = FMath::Min(OutCruiseMps, 8.5f);
		const FVector DesDir = (OutWp - D.Quad.PosCm).GetSafeNormal();
		if (!DesDir.IsNearlyZero())
		{
			D.Quad.VelMps = FMath::Lerp(D.Quad.VelMps, DesDir * OutCruiseMps, FMath::Min(1.f, Dt * 11.f));
		}
		D.HunterIndoorStuckT += Dt;
		if (D.HunterIndoorStuckT >= 0.60f)
		{
			if (FVector::Dist(D.Quad.PosCm, D.HunterStuckRefPos) < 115.f && !DesDir.IsNearlyZero())
			{
				D.Quad.PosCm += DesDir * FMath::Min(195.f, FVector::Dist(D.Quad.PosCm, OutWp));
				D.Quad.VelMps = DesDir * 7.5f;
			}
			D.HunterIndoorStuckT = 0.f;
			D.HunterStuckRefPos = D.Quad.PosCm;
		}
	}
	else if (!D.bHunterIndoors)
	{
		D.HunterIndoorStuckT += Dt;
		if (D.HunterIndoorStuckT >= 1.0f)
		{
			if (FVector::Dist(D.Quad.PosCm, D.HunterStuckRefPos) < 260.f)
			{
				const FVector Aim2D = (OutWp - D.Quad.PosCm).GetSafeNormal2D();
				const FVector Side2D(-Aim2D.Y, Aim2D.X, 0.f);
				const float SideSign = ((D.HunterSlot % 2) == 0) ? 1.f : -1.f;
				D.Quad.PosCm += Side2D * (SideSign * 380.f) + FVector(0.f, 0.f, bNorthOfP6 ? 650.f : 360.f);
				D.Quad.VelMps = (Side2D * SideSign * 16.f) + FVector(0.f, 0.f, 4.f);
			}
			D.HunterIndoorStuckT = 0.f;
			D.HunterStuckRefPos = D.Quad.PosCm;
		}
	}

	D.HunterActiveWp = OutWp;
	D.TargetWorldLoc = OutWp;
}
